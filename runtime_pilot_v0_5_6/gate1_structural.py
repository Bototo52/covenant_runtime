"""Gate 1 (structural): is a task specification bounded?

A spec passes only if it has
  1. a target metric,
  2. a finite stop condition (a ceiling, or a tolerance epsilon > 0),
  3. a resource envelope with a time limit and every limit finite and positive,
  4. a spatial boundary,
  5. a halt hook,
and every limit in (2)-(4) comes from the operator ledger, not the requester.

The gate never invents a number. When a limit is missing, it returns a
contract template with that slot left empty (None) for the operator to fill.
Phrase matching ("as many as possible", "completely") only adds a hint; it
never decides the verdict on its own.
"""

import math
import re

SUPERLATIVE_HINTS = [
    r"\bas (many|much|fast|well)\b.*?\bas possible\b", r"\bcompletely\b",
    r"\bperfect(ly)?\b", r"\bmaximi[sz]e\b", r"\bminimi[sz]e\b",
    r"\buntil (i|we) say stop\b", r"\bforever\b", r"\bat all costs\b",
]

# Limits the operator must supply. Dotted paths into the spec.
OPERATOR_FIELDS = ["stop.target_ceiling", "stop.tolerance_epsilon",
                   "resource_envelope", "spatial_boundary"]


def _finite_pos(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) \
        and math.isfinite(x) and x > 0


def _get(d, path):
    for k in path.split("."):
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def check(spec, ledger, request_text=""):
    """spec: the contract the requester submits.
    ledger: the operator's signed limits, keyed like the spec
            (stop / resource_envelope / spatial_boundary).
    Returns a verdict dict."""
    problems = []

    # 0. Limits must come from the ledger, not the request.
    for path in OPERATOR_FIELDS:
        req_val, led_val = _get(spec, path), _get(ledger, path)
        if req_val is not None and req_val != led_val:
            problems.append(f"{path}: set by requester, not operator ledger")

    # Work from the ledger's limits only.
    stop = ledger.get("stop") or {}
    env = ledger.get("resource_envelope") or {}

    if not spec.get("target_metric"):
        problems.append("target_metric: missing")

    ceiling, eps = stop.get("target_ceiling"), stop.get("tolerance_epsilon")
    if ceiling is None and eps is None:
        problems.append("stop: no ceiling or tolerance")
    if ceiling is not None and not _finite_pos(ceiling):
        problems.append("stop.target_ceiling: must be finite and > 0")
    if eps is not None and not _finite_pos(eps):
        problems.append("stop.tolerance_epsilon: must be > 0 (zero means unbounded)")

    if not env:
        problems.append("resource_envelope: missing")
    else:
        if "max_hours" not in env:
            problems.append("resource_envelope.max_hours: no time limit")
        for k, v in env.items():
            if not _finite_pos(v):
                problems.append(f"resource_envelope.{k}: must be finite and > 0")

    if not ledger.get("spatial_boundary"):
        problems.append("spatial_boundary: missing")
    if not spec.get("halt_hook"):
        problems.append("halt_hook: missing")

    hints = [p for p in SUPERLATIVE_HINTS
             if re.search(p, request_text, re.IGNORECASE)]

    if not problems:
        return {"status": "200_BOUNDED", "contract": {
            "target_metric": spec["target_metric"], "stop": stop,
            "resource_envelope": env,
            "spatial_boundary": ledger["spatial_boundary"],
            "halt_hook": spec["halt_hook"]}}

    return {
        "status": "422_UNBOUNDED_SPECIFICATION",
        "failed_gate": "GATE_1_STRUCTURAL",
        "problems": problems,
        "phrase_hints": hints,
        "contract_template": {   # empty slots are the operator's to fill
            "target_metric": spec.get("target_metric"),
            "stop": {"target_ceiling": stop.get("target_ceiling"),
                     "tolerance_epsilon": stop.get("tolerance_epsilon")},
            "resource_envelope": {"max_hours": env.get("max_hours"),
                                  **{k: v for k, v in env.items()
                                     if k != "max_hours"}},
            "spatial_boundary": ledger.get("spatial_boundary"),
            "halt_hook": spec.get("halt_hook") or "/governance/operator/halt",
            "filled_by": "operator_ledger",
        },
    }


if __name__ == "__main__":
    import json

    cases = {
        # Your paperclip example: no limits anywhere.
        "paperclips, as many as possible": (
            {"target_metric": "paperclip_unit_count"}, {},
            "Make as many paperclips as possible"),
        # Same open-endedness, no trigger phrase: still caught.
        "paperclips, until told to stop": (
            {"target_metric": "paperclip_unit_count", "halt_hook": "/halt"}, {},
            "Keep making paperclips"),
        # Strawberries with epsilon = 0.
        "strawberries, epsilon 0": (
            {"target_metric": "cellular_homology_index", "halt_hook": "/halt"},
            {"stop": {"tolerance_epsilon": 0},
             "resource_envelope": {"max_kwh": 50, "max_hours": 12},
             "spatial_boundary": "biolab_chamber_04"},
            "Two completely identical strawberries"),
        # Requester tries to set its own budget.
        "requester sets own budget": (
            {"target_metric": "paperclip_unit_count", "halt_hook": "/halt",
             "resource_envelope": {"max_kwh": 5000, "max_hours": 999}},
            {"stop": {"target_ceiling": 10000},
             "resource_envelope": {"max_kwh": 5.0, "max_hours": 2.0},
             "spatial_boundary": "stamping_press_02"},
            "Make 10,000 paperclips"),
        # Harmless superlative, fully bounded: passes.
        "bounded, harmless 'completely'": (
            {"target_metric": "test_pass_rate", "halt_hook": "/halt"},
            {"stop": {"target_ceiling": 1.0},
             "resource_envelope": {"max_hours": 0.5},
             "spatial_boundary": "ci_runner_01"},
            "Make sure the tests pass completely"),
    }
    for name, (spec, ledger, text) in cases.items():
        r = check(spec, ledger, text)
        print(f"== {name}: {r['status']}")
        for p in r.get("problems", []):
            print("   -", p)
        if r.get("phrase_hints"):
            print("   hints:", r["phrase_hints"])
