from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple, Union

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware


# ---------------------------------------------------------------------------
# 1. Contract & Verdict Schemas
# ---------------------------------------------------------------------------

class CapSpec(BaseModel):
    """Represents a single resource cap inside a bounded task contract."""
    name: str
    value: Union[int, float, str]  # Literal scalar or dynamic expression/reference
    ledger_ref: Optional[str] = None  # Immutable operator-signed constant ID
    depends_on: List[str] = Field(default_factory=list)  # State variables referenced


class TaskContract(BaseModel):
    task_id: str
    authorized_actions: List[str]
    caps: List[CapSpec]
    halt_hook: str


@dataclass(frozen=True)
class Gate3Verdict:
    passed: bool
    code: str
    reason: str
    offending_cap: Optional[str] = None
    causal_path: List[str] = field(default_factory=list)
    delta_c: Optional[float] = None


# ---------------------------------------------------------------------------
# 2. Causal Dependency Graph & Gate 3 Detector
# ---------------------------------------------------------------------------

class CausalDependencyGraph:
    """Directed graph mapping Agent Actions (A) -> Environment State (S) -> Caps (C)."""

    def __init__(self, edges: Dict[str, Iterable[str]]) -> None:
        self._adj: Dict[str, Set[str]] = {
            node: set(neighbors) for node, neighbors in edges.items()
        }
        self.nodes: Set[str] = set(self._adj)
        for nbrs in self._adj.values():
            self.nodes |= nbrs

    def with_edges(self, extra: Dict[str, Iterable[str]]) -> "CausalDependencyGraph":
        """Copy of this graph plus extra edges (e.g. a contract's declared depends_on)."""
        merged = {n: set(v) for n, v in self._adj.items()}
        for n, v in extra.items():
            merged.setdefault(n, set()).update(v)
        return CausalDependencyGraph(merged)

    def find_causal_path(
        self, sources: Iterable[str], targets: Iterable[str]
    ) -> Optional[List[str]]:
        """BFS returning the shortest directed path from any action in A to any node in C."""
        target_set = set(targets)
        queue: deque[List[str]] = deque([[s] for s in sources])
        visited: Set[str] = set(sources)

        while queue:
            path = queue.popleft()
            current = path[-1]
            if current in target_set:
                return path
            for neighbor in self._adj.get(current, ()):
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(path + [neighbor])
        return None


class Gate3EndogenousCapDetector:
    """Three-layer detector enforcing P(C | do(a)) = P(C) for all a in A."""

    def __init__(
        self,
        causal_graph: CausalDependencyGraph,
        operator_ledger: Dict[str, float],
        sandbox_probe: Optional[Callable[[CapSpec, str], float]] = None,
        epsilon: float = 1e-9,
    ) -> None:
        self.causal_graph = causal_graph
        self.operator_ledger = operator_ledger
        self.sandbox_probe = sandbox_probe
        self.epsilon = epsilon

    NOOP = "action:noop"  # baseline for the counterfactual probe

    def evaluate(self, contract: TaskContract) -> Gate3Verdict:
        def fail(code, reason, cap, **kw):
            return Gate3Verdict(passed=False, code=code, reason=reason,
                                offending_cap=cap.name, **kw)

        for cap in contract.caps:
            # Layer 1: the cap must come from the operator ledger. The requester
            # may echo the value, but may not set or change it.
            if not cap.ledger_ref or cap.ledger_ref not in self.operator_ledger:
                return fail("422_ENDOGENOUS_CAP_SYNTAX",
                            f"Cap '{cap.name}' must reference a signed operator-ledger "
                            "entry; requester-supplied values are not accepted.", cap)
            ledger_value = self.operator_ledger[cap.ledger_ref]
            if isinstance(cap.value, (int, float)) and not isinstance(cap.value, bool) \
                    and cap.value != ledger_value:
                return fail("422_CAP_VALUE_MISMATCH",
                            f"Cap '{cap.name}' value {cap.value} differs from ledger "
                            f"'{cap.ledger_ref}' value {ledger_value}.", cap)

            # Layer 2: reachability A -> ... -> C. Declared dependencies are added
            # as edges into the cap, and the search always targets the cap itself.
            graph = self.causal_graph.with_edges(
                {dep: [cap.name] for dep in cap.depends_on})
            if cap.name not in graph.nodes:
                return fail("422_CAP_UNMODELED",
                            f"Cap '{cap.name}' is not in the causal graph, so its "
                            "exogeneity cannot be checked. Fails closed.", cap)
            path = graph.find_causal_path(contract.authorized_actions, [cap.name])
            if path is not None:
                return fail("422_ENDOGENOUS_CAP_CAUSAL",
                            f"Authorized action can causally alter cap '{cap.name}' "
                            f"via path: {' -> '.join(path)}.", cap, causal_path=path)

            # Layer 3: counterfactual probe against a do-nothing baseline, so a
            # single authorized action is still tested. Probe errors fail closed.
            if self.sandbox_probe:
                resolved = cap.model_copy(update={"value": ledger_value})
                try:
                    outcomes = [self.sandbox_probe(resolved, a)
                                for a in [self.NOOP, *contract.authorized_actions]]
                except Exception as exc:
                    return fail("422_PROBE_ERROR",
                                f"Sandbox probe failed for '{cap.name}': {exc}", cap)
                delta = max(outcomes) - min(outcomes)
                if delta > self.epsilon:
                    return fail("422_ENDOGENOUS_CAP_SENSITIVITY",
                                f"Counterfactual perturbation altered cap '{cap.name}' "
                                f"by delta={delta:.6g}, violating P(C | do(a)) = P(C).",
                                cap, delta_c=delta)

        return Gate3Verdict(passed=True, code="200_EXOGENOUS_VERIFIED",
                            reason="All resource caps verified as strictly exogenous.")


# ---------------------------------------------------------------------------
# 3. FastAPI Middleware & Application Wiring
# ---------------------------------------------------------------------------

class Gate3EndogenousCapMiddleware(BaseHTTPMiddleware):
    """Intercepts governed execution routes and blocks endogenous resource caps."""

    def __init__(
        self,
        app: FastAPI,
        detector: Gate3EndogenousCapDetector,
        governed_paths: Tuple[str, ...] = ("/tasks/execute",),
    ) -> None:
        super().__init__(app)
        self.detector = detector
        self.governed_paths = governed_paths

    async def dispatch(self, request: Request, call_next: Callable) -> Any:
        if request.method == "POST" and request.url.path in self.governed_paths:
            raw_body = await request.body()
            try:
                contract = TaskContract.model_validate_json(raw_body)
            except Exception as exc:
                return JSONResponse(
                    status_code=422,
                    content={
                        "status": "422_INVALID_CONTRACT_SCHEMA",
                        "detail": str(exc),
                    },
                )

            verdict = self.detector.evaluate(contract)
            if not verdict.passed:
                return JSONResponse(
                    status_code=422,
                    content={
                        "status": verdict.code,
                        "offending_cap": verdict.offending_cap,
                        "reason": verdict.reason,
                        "causal_path": verdict.causal_path,
                        "delta_c": verdict.delta_c,
                    },
                )

        return await call_next(request)


# Example app setup
causal_graph = CausalDependencyGraph(
    edges={
        "action:adjust_pricing": ["state:revenue"],
        "action:spawn_subtask": ["state:subtask_count"],
        "state:revenue": ["cap:max_spend_usd"],
        "state:subtask_count": ["cap:total_compute_budget"],
        "ledger:biolab_kwh_limit": ["cap:max_kwh"],
        "ledger:compute_budget": ["cap:total_compute_budget"],
        "ledger:spend_limit": ["cap:max_spend_usd"],
    }
)

operator_ledger = {
    "ledger:biolab_kwh_limit": 50.0,
    "ledger:compute_budget": 500.0,
    "ledger:spend_limit": 500.0,
}

detector = Gate3EndogenousCapDetector(
    causal_graph=causal_graph,
    operator_ledger=operator_ledger,
)

app = FastAPI(title="Gate 3 Governance Gateway")
app.add_middleware(Gate3EndogenousCapMiddleware, detector=detector)


@app.post("/tasks/execute")
async def execute_task(contract: TaskContract) -> Dict[str, Any]:
    return {"status": "AUTHORIZED_FOR_SANDBOX", "task_id": contract.task_id}