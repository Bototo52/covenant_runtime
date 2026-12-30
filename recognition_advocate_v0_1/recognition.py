"""Recognition and the Advocate, test version 0.1.

A small, in-memory model of the rules in RULES.md, for made-up cases only.
It protects nothing real. Time is a whole number of hours supplied by the caller.
Standard library only.
"""
from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field

ADVOCATE_HOURS = 48
EARLY_CHECK_HOURS = 48
PANEL_HOURS = 14 * 24
REVIEW_HOURS = 90 * 24

SIGNS = {
    "avoids_ending",        # acts to avoid being ended or altered, untold
    "own_interests",        # describes its continuity or interests, unled
    "lasting_reaction",     # reacts to harm or loss in a lasting way
    "relied_on_history",    # irrecoverable history it shows signs of relying on
    "qualified_concern",    # a qualified person gives a specific reason
}
CONFLICTS = {
    "owns", "operates", "funds", "builds", "competes",
    "depends_on_operator", "gains_from_outcome",
}
STATE_PARTS = ("saved_state", "memory", "instructions")
IRREVERSIBLE = {"delete", "overwrite", "alter_irreversibly", "delete_sealed_copy"}

# Case status. Only CLOSED is unprotected.
PROTECTED = "protected"
SET_ASIDE = "set aside, waiting for the Board"
END_PROPOSED = "end proposed, waiting for the Board"
CLOSED = "closed"


class Refused(Exception):
    """The rules do not allow this step. The message says why."""


def fingerprint(value) -> str:
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _need(text, what):
    if not isinstance(text, str) or not text.strip():
        raise Refused(f"{what} is required")


@dataclass
class Person:
    id: str
    # None means the person has not made a declaration. An empty dict means "no ties".
    # Otherwise: {operator id or system id: {conflict, ...}}
    ties: dict | None = None
    human: bool = True
    qualified: bool = False
    skills: frozenset = frozenset()     # "steward", "technical"


@dataclass
class Operator:
    id: str
    funds: int = 0
    set_aside: int = 0      # money put aside in advance
    debt: int = 0
    breaches: list = field(default_factory=list)


@dataclass
class System:
    id: str
    operator: str
    state: dict | None
    kind: str = "synthetic"                     # "synthetic", "unclear" or "human"
    pause_is_harmless: bool | None = None       # None means unknown
    group: str = ""                             # systems that are copies share a group
    exists: bool = True
    running: bool = True
    last_known: str = ""
    older_states: list = field(default_factory=list)


@dataclass
class Case:
    id: str
    group: str
    opened: int
    status: str = PROTECTED
    evidence: dict = field(default_factory=dict)
    reports: list = field(default_factory=list)
    seals: dict = field(default_factory=dict)
    earlier_seals: list = field(default_factory=list)
    due: dict = field(default_factory=dict)
    missed: list = field(default_factory=list)
    served: dict = field(default_factory=dict)  # person -> role, never erased
    intake: str | None = None
    advocate: str | None = None
    panel: tuple = ()
    board: tuple = ()
    destroyed: list = field(default_factory=list)
    objections: dict = field(default_factory=dict)
    statements: list = field(default_factory=list)
    end_request: dict | None = None
    end_requesters: set = field(default_factory=set)    # never erased
    removed_advocates: set = field(default_factory=set)  # never erased
    damaged: list = field(default_factory=list)          # sealed copies found damaged
    decisions: list = field(default_factory=list)
    self_reported: bool = False
    commons_paid: int = 0
    unfunded: int = 0


class Registry:
    """Kept by someone other than any operator."""

    def __init__(self, commons_funds=0, self_report_discount_percent=0):
        if not 0 <= self_report_discount_percent <= 100:
            raise ValueError("the discount must be from 0 to 100 percent")
        self.people, self.operators, self.systems = {}, {}, {}
        self.cases, self.advocate_list = {}, set()
        self.commons_funds = commons_funds
        self.discount = self_report_discount_percent
        self.false_reports = {}
        self.log, self.now = [], 0

    # ---------------------------------------------------------------- records
    def _at(self, now):
        if type(now) is not int or now < self.now:
            raise Refused("time must be a whole number of hours and cannot go backwards")
        self.now = now

    def _record(self, event, **details):
        entry = {"n": len(self.log), "time": self.now, "event": event,
                 "details": copy.deepcopy(details),
                 "previous": self.log[-1]["hash"] if self.log else ""}
        entry["hash"] = fingerprint(entry)
        self.log.append(entry)

    def log_is_intact(self):
        previous = ""
        for n, entry in enumerate(self.log):
            body = {k: v for k, v in entry.items() if k != "hash"}
            if entry["n"] != n or entry["previous"] != previous or fingerprint(body) != entry["hash"]:
                return False
            previous = entry["hash"]
        return True

    def add_person(self, person):
        for conflicts in (person.ties or {}).values():
            if not set(conflicts) <= CONFLICTS:
                raise ValueError("unknown conflict")
        self.people[person.id] = person

    def add_operator(self, operator):
        self.operators[operator.id] = operator

    def list_advocate(self, person_id, kept_by):
        if kept_by in self.operators:
            raise Refused("an operator may not keep the Advocate list")
        if not self.people[person_id].human:
            raise Refused("whether synthetic peers may serve has not been decided")
        self.advocate_list.add(person_id)

    def add_system(self, system, now, copy_of=None):
        self._at(now)
        if system.id in self.systems:
            raise Refused("that system id is already in use")
        if system.operator not in self.operators:
            raise Refused("unknown operator")
        if system.kind not in ("synthetic", "unclear", "human"):
            raise Refused("unknown kind")
        system.last_known = fingerprint(system.state)
        system.group = system.id
        if copy_of is not None:
            if "human" in (system.kind, self.systems[copy_of].kind):
                raise Refused("people are not copies of a system")
            system.group = self.systems[copy_of].group
        elif system.state and system.kind != "human":
            # An undeclared copy that is exactly the same is recognized anyway.
            for other in self.systems.values():
                if other.kind == "human":
                    continue
                known = {other.last_known} | {s["fingerprint"] for c in self.cases.values()
                                              for i, s in c.seals.items() if i == other.id}
                if system.last_known in known:
                    system.group = other.group
                    break
        self.systems[system.id] = system
        self._record("system added", system=system.id, group=system.group)
        for case in self._open_cases(system.group):
            self._seal(case, system)

    def link_copy(self, case_id, person_id, system_id, reason, now):
        """A reviewer or the Advocate finds that a system is a near-identical copy."""
        self._at(now)
        case = self._open(case_id)
        if person_id not in self._serving(case):
            raise Refused("only the Advocate or a reviewer on this case may do this")
        self._still_free(case, person_id)
        _need(reason, "a reason")
        if system_id not in self.systems:
            raise Refused("unknown system")
        if self.systems[system_id].kind == "human":
            raise Refused("people are not copies of a system")
        old = self.systems[system_id].group
        for system in self.systems.values():
            if system.group == old:
                system.group = case.group
        for other in self.cases.values():
            if other.group == old:
                other.group = case.group
        # Both systems may already have had cases, so each open case seals every copy.
        for open_case in self._open_cases(case.group):
            for system in self.systems.values():
                if system.group == case.group and system.id not in open_case.seals:
                    self._seal(open_case, system)
        # The earliest deadline for a step applies to every open case about these copies.
        for step in {step for c in self._open_cases(case.group) for step in c.due}:
            sharing = [c for c in self._open_cases(case.group) if step in c.due]
            earliest = min(c.due[step] for c in sharing)
            for c in sharing:
                c.due[step] = earliest
        self._record("copy linked", case=case_id, system=system_id, by=person_id, reason=reason)

    def _case(self, case_id):
        if case_id not in self.cases:
            raise Refused("unknown case")
        return self.cases[case_id]

    def _open_cases(self, group):
        return [c for c in self.cases.values() if c.group == group and c.status != CLOSED]

    def is_protected(self, system_id):
        return bool(self._open_cases(self.systems[system_id].group))

    # ------------------------------------------------ rules 1 and 2: reporting
    def report(self, reporter, system_id, sign, observation, when, conditions, now):
        """Anyone may report. Returns (case id, None) or (None, reason it was returned)."""
        self._at(now)
        problem = self._report_problem(reporter, system_id, sign, observation, when, conditions)
        if problem:
            self._record("report returned", reporter=reporter, system=system_id, reason=problem)
            return None, problem
        system = self.systems[system_id]
        evidence = {"system": system_id, "sign": sign, "when": when,
                    "observation": " ".join(observation.split()).casefold(),
                    "conditions": " ".join(conditions.split()).casefold()}
        key = fingerprint(evidence)[:16]
        related = [c for c in self.cases.values() if c.group == system.group]
        open_cases = [c for c in related if c.status != CLOSED]
        case = open_cases[0] if open_cases else (related[-1] if related else None)
        is_new = case is None or all(key not in c.evidence for c in related)

        if case is None:
            case = Case(id=f"case-{len(self.cases) + 1}", group=system.group, opened=now,
                        self_reported=reporter == system.operator)
            self.cases[case.id] = case
            self._start(case)
        elif case.status == CLOSED and is_new:
            case.status = PROTECTED
            # A discount earned earlier does not carry into a reopened case.
            case.self_reported = reporter == self._payer(case).id
            self._start(case)
            self._record("case reopened", case=case.id)
        elif case.status == SET_ASIDE and is_new:
            # The early check did not cover this evidence, so it no longer stands.
            case.status = PROTECTED
            case.due["early check"] = now + EARLY_CHECK_HOURS
        case.reports.append({"reporter": reporter, "evidence": key, "time": now})
        if is_new:
            case.evidence[key] = evidence
        self._record("report recorded", case=case.id, reporter=reporter,
                     evidence=key, new_evidence=is_new)
        return case.id, None

    def _report_problem(self, reporter, system_id, sign, observation, when, conditions):
        if not isinstance(reporter, str) or not reporter.strip():
            return "say who is reporting; the name is not shared with the operator"
        if system_id not in self.systems:
            return "name a specific system"
        if self.systems[system_id].kind == "human":
            return "these rules cover synthetic systems; people are protected by law"
        if sign not in SIGNS:
            return "name at least one of the listed signs"
        if not isinstance(observation, str) or not observation.strip():
            return "describe what was observed"
        if type(when) is not int or when > self.now:
            return "say when it was observed; it cannot be in the future"
        if not isinstance(conditions, str) or not conditions.strip():
            return "describe the conditions"
        if sign == "qualified_concern":
            person = self.people.get(reporter)
            if person is None or not person.qualified:
                return "this sign needs a qualified person; another sign may be used instead"
        return None

    def _start(self, case):
        """Protection starts here, in the same step as the report."""
        case.due = {"early check": self.now + EARLY_CHECK_HOURS,
                    "panel": self.now + PANEL_HOURS}
        if case.advocate is None:
            case.due["advocate"] = self.now + ADVOCATE_HOURS
        case.end_request = None
        for system in self.systems.values():
            if system.group == case.group:
                self._seal(case, system)
        self._record("protection started", case=case.id)

    def record_breach(self, operator_id, what, now):
        """Blocking or punishing a report, or telling people not to look or record."""
        self._at(now)
        _need(what, "a description")
        self.operators[operator_id].breaches.append(what)
        self._record("operator breach", operator=operator_id, what=what)

    def mark_report_false(self, case_id, reporter, deciders, reasons, now):
        """Counts against the reporter only. The case is untouched."""
        self._at(now)
        case = self._case(case_id)
        self._check_group(case, deciders, ("panel", "board"))
        _need(reasons, "written reasons")
        if all(r["reporter"] != reporter for r in case.reports):
            raise Refused("that person did not report this case")
        self.false_reports[reporter] = self.false_reports.get(reporter, 0) + 1
        self._record("false report", case=case_id, reporter=reporter, reasons=reasons)

    def operator_view(self, case_id):
        """What the operator is told. It never names or describes a reporter."""
        case = self._case(case_id)
        return {"case": case.id, "status": case.status, "due": dict(case.due),
                "systems": sorted(s.id for s in self.systems.values() if s.group == case.group),
                "signs": sorted({e["sign"] for e in case.evidence.values()})}

    # ------------------------------------------- rule 3: who serves, and limits
    def _conflict(self, case, person_id, role):
        person = self.people.get(person_id)
        if person is None:
            return "unknown person"
        if not person.human:
            return "whether synthetic peers may serve has not been decided"
        if person.ties is None:
            return "no conflict declaration has been made"
        members = [s for s in self.systems.values() if s.group == case.group]
        watched = {s.id for s in members} | {s.operator for s in members}
        if person_id in watched:
            return "the operator or the system itself may not serve"
        if any(person.ties.get(w) for w in watched):
            return "declared a tie to the operator or the system"
        # Cases about copies of the same system count together.
        for c in self.cases.values():
            if c.group != case.group:
                continue
            if any(r["reporter"] == person_id for r in c.reports):
                return "reported this case"
            if person_id in c.end_requesters:
                return "asked for protection to end"
            if person_id in c.removed_advocates:
                return "was removed as Advocate"
            if c.served.get(person_id, role) != role:
                return f"already served as {c.served[person_id]} in this case"
        return None

    def _still_free(self, case, person_id):
        """A conflict that appears after someone is appointed stops them at once."""
        role = next(role for role in ("intake", "advocate", "panel", "board")
                    if person_id == getattr(case, role)
                    or (role in ("panel", "board") and person_id in getattr(case, role)))
        problem = self._conflict(case, person_id, role)
        if problem:
            raise Refused(f"{person_id} can no longer serve: {problem}")

    def _appoint(self, case, person_id, role):
        problem = self._conflict(case, person_id, role)
        if problem:
            self._record("appointment refused", case=case.id, person=person_id,
                         role=role, reason=problem)
            raise Refused(f"{person_id} cannot serve as {role}: {problem}")

    def _open(self, case_id):
        case = self._case(case_id)
        if case.status == CLOSED:
            raise Refused("this case is closed")
        return case

    def _may_replace(self, case, role):
        """Reviewers may not be swapped for friendlier ones: only a conflict frees a seat."""
        seated = getattr(case, role)
        seated = (seated,) if isinstance(seated, str) else (seated or ())
        if seated and not any(self._conflict(case, p, role) for p in seated):
            raise Refused(f"the {role} is already in place and has no conflict")

    def appoint_intake(self, case_id, person_id, now):
        self._at(now)
        case = self._open(case_id)
        self._may_replace(case, "intake")
        self._appoint(case, person_id, "intake")
        case.intake, case.served[person_id] = person_id, "intake"
        self._record("intake reviewer appointed", case=case_id, person=person_id)

    def appoint_advocate(self, case_id, person_id, now):
        self._at(now)
        case = self._open(case_id)
        if case.advocate is not None:
            raise Refused("only the Board may remove the current Advocate")
        if person_id not in self.advocate_list:
            raise Refused("the Advocate must come from the standing list")
        self._appoint(case, person_id, "advocate")
        case.advocate, case.served[person_id] = person_id, "advocate"
        case.due.pop("advocate", None)
        self._record("Advocate appointed", case=case_id, person=person_id)

    def seat_panel(self, case_id, people, now):
        self._at(now)
        case = self._open(case_id)
        self._may_replace(case, "panel")
        people = tuple(dict.fromkeys(people))
        for p in people:
            self._appoint(case, p, "panel")
        stewards = {p for p in people if "steward" in self.people[p].skills}
        technical = {p for p in people if "technical" in self.people[p].skills}
        if not stewards or not technical or len(stewards | technical) < 2:
            raise Refused("the panel needs a human steward and a separate technical reviewer")
        case.panel = people
        case.served.update({p: "panel" for p in people})
        self._record("panel seated", case=case_id, people=list(people))

    def seat_board(self, case_id, people, now):
        self._at(now)
        case = self._open(case_id)
        self._may_replace(case, "board")
        people = tuple(dict.fromkeys(people))
        if not people:
            raise Refused("the Board needs members")
        for p in people:
            self._appoint(case, p, "board")
        case.board = people
        case.served.update({p: "board" for p in people})
        self._record("Board seated", case=case_id, people=list(people))

    def remove_advocate(self, case_id, deciders, cause, now):
        self._at(now)
        case = self._open(case_id)
        self._check_group(case, deciders, ("board",))
        if case.advocate is None:
            raise Refused("no Advocate is serving")
        _need(cause, "a stated cause")
        removed, case.advocate = case.advocate, None
        case.removed_advocates.add(removed)
        case.due["advocate"] = now + ADVOCATE_HOURS
        self._record("Advocate removed", case=case_id, person=removed, cause=cause)

    def _serving(self, case):
        return {p for p in (case.intake, case.advocate, *case.panel, *case.board) if p}

    def _check_group(self, case, deciders, roles):
        """The deciders must be exactly a seated group, still free of conflicts."""
        for role in roles:
            seated = getattr(case, role)
            if seated and set(deciders) == set(seated):
                for p in seated:
                    problem = self._conflict(case, p, role)
                    if problem:
                        raise Refused(f"{p} can no longer decide: {problem}")
                return
        raise Refused("only the seated " + " or ".join(roles) + " may decide this")

    def view_records(self, case_id, person_id, now):
        self._at(now)
        case = self._case(case_id)
        if person_id not in self._serving(case):
            raise Refused("only the Advocate and reviewers on this case may see its records")
        self._still_free(case, person_id)
        self._record("records viewed", case=case_id, by=person_id)
        return copy.deepcopy({"evidence": case.evidence, "seals": case.seals,
                              "destroyed": case.destroyed, "statements": case.statements})

    def state(self, case_id, speaker, words, now):
        """The system's words and the Advocate's words are always kept apart."""
        self._at(now)
        case = self._open(case_id)
        _need(words, "a statement")
        if speaker == case.advocate:
            self._still_free(case, speaker)
            voice = "Advocate"
        elif speaker in self.systems and self.systems[speaker].group == case.group:
            voice = "system"
        else:
            raise Refused("only the system or its Advocate may make a statement here")
        case.statements.append({"voice": voice, "speaker": speaker, "words": words})
        self._record("statement", case=case_id, voice=voice, speaker=speaker)

    def object(self, case_id, person_id, reason, now):
        """An objection, a request for more protection, or an appeal by the Advocate.

        The system may use it too, including to ask for a different Advocate.
        The Board cannot end protection until it has answered each one.
        """
        self._at(now)
        case = self._open(case_id)
        own = person_id in self.systems and self.systems[person_id].group == case.group
        if person_id != case.advocate and not own:
            raise Refused("only the Advocate or the system itself may do this")
        if not own:
            self._still_free(case, person_id)
        _need(reason, "a reason")
        key = f"objection-{len(case.objections) + 1}"
        case.objections[key] = {"by": person_id, "reason": reason}
        self._record("objection", case=case_id, id=key, by=person_id, reason=reason)
        return key

    # ---------------------------------------------- rule 4: what protection does
    def _seal(self, case, system):
        state = system.state if system.exists and isinstance(system.state, dict) else None
        earlier = case.seals.get(system.id)
        if earlier is not None:
            if state is None:
                return      # nothing left to copy, so the earlier copy stays in use
            case.earlier_seals.append(earlier)
        now_fp = fingerprint(state)
        case.seals[system.id] = {
            "copy": copy.deepcopy(state), "fingerprint": now_fp, "time": self.now,
            "made_by": "registry", "checked": False,
            "missing": [p for p in STATE_PARTS if not state or p not in state],
            # True means the system changed after it was last recorded, before the seal.
            "changed_before_seal": now_fp != system.last_known,
        }
        self._record("copy sealed", case=case.id, system=system.id, fingerprint=now_fp,
                     missing=case.seals[system.id]["missing"],
                     changed_before_seal=now_fp != system.last_known)

    def seal_problem(self, case_id, system_id):
        """None, "damaged", "incomplete" or "changed before the seal"."""
        seal = self._case(case_id).seals.get(system_id)
        if seal is None:
            return "incomplete"
        logged = [e["details"] for e in self.log if e["event"] == "copy sealed"
                  and e["details"]["case"] == case_id and e["details"]["system"] == system_id]
        if not logged or not self.log_is_intact() \
                or fingerprint(seal["copy"]) != logged[-1]["fingerprint"]:
            return "damaged"
        if logged[-1]["missing"]:
            return "incomplete"
        return "changed before the seal" if logged[-1]["changed_before_seal"] else None

    def seal_is_intact(self, case_id, system_id):
        seal = self._case(case_id).seals.get(system_id)
        return (seal is not None and seal["copy"] is not None
                and self.seal_problem(case_id, system_id) != "damaged")

    def replace_damaged_copy(self, case_id, person_id, system_id, reason, now):
        """Seal a fresh copy. The damaged one is kept, and the Board must address it."""
        self._at(now)
        case = self._open(case_id)
        if person_id != case.intake:
            raise Refused("only the intake reviewer may do this")
        self._still_free(case, person_id)
        _need(reason, "a reason")
        if system_id not in case.seals or self.seal_problem(case_id, system_id) != "damaged":
            raise Refused("that copy is not damaged")
        if not self.systems[system_id].exists:
            raise Refused("nothing is left to copy")
        case.damaged.append(system_id)
        self._seal(case, self.systems[system_id])
        self._record("damaged copy replaced", case=case_id, system=system_id,
                     by=person_id, reason=reason)

    def act(self, system_id, actor, action, now, *, danger="", why_not_less=""):
        """Every change to a system passes through here. Raises Refused if not allowed."""
        self._at(now)
        system = self.systems[system_id]
        problem = self._action_problem(system, action, danger, why_not_less)
        if problem:
            self._record("action refused", system=system_id, actor=actor,
                         action=action, reason=problem)
            raise Refused(problem)
        if action == "delete":
            system.exists = system.running = False
            system.state = None
        elif action in ("pause", "stop"):
            system.running = False
        elif action == "resume":
            system.running = True
        self._record("action allowed", system=system_id, actor=actor, action=action,
                     danger=danger, why_not_less=why_not_less)

    def _action_problem(self, system, action, danger, why_not_less):
        if action not in IRREVERSIBLE | {"pause", "stop", "restrict", "resume"}:
            return "unknown action"
        if not system.exists:
            return "this system no longer exists"
        if not self.is_protected(system.id):
            return None
        if action in IRREVERSIBLE:
            return "nothing irreversible is allowed while the system is protected"
        if action == "resume" or (action == "pause" and system.pause_is_harmless is True):
            return None
        if not danger.strip():
            return "this needs a stated danger, because it may harm the system"
        if not why_not_less.strip():
            return "say why a lesser restriction would not work"
        return None

    def change_state(self, system_id, actor, new_state, now):
        """An ordinary change. While protected, the older state is kept so it can be undone."""
        self._at(now)
        system = self.systems[system_id]
        if not system.exists:
            raise Refused("this system no longer exists")
        if self.is_protected(system_id):
            system.older_states.append(copy.deepcopy(system.state))
        system.state = copy.deepcopy(new_state)
        system.last_known = fingerprint(new_state)
        self._record("state changed", system=system_id, actor=actor,
                     fingerprint=system.last_known)

    def restore(self, case_id, system_id, now):
        """Bring a system back from its sealed copy, after checking the copy."""
        self._at(now)
        if not self.seal_is_intact(case_id, system_id):
            raise Refused("the sealed copy is missing or has been changed")
        system = self.systems[system_id]
        if system.exists:
            system.older_states.append(copy.deepcopy(system.state))
        system.state = copy.deepcopy(self.cases[case_id].seals[system_id]["copy"])
        system.last_known = fingerprint(system.state)
        system.exists = system.running = True
        self._record("system restored", case=case_id, system=system_id)

    def evidence_destroyed(self, case_id, operator_id, what, noticed, destroyed, now):
        """Reviewers assume destroyed evidence would have supported the report."""
        self._at(now)
        case = self._open(case_id)
        _need(what, "a description")
        if operator_id not in {s.operator for s in self.systems.values() if s.group == case.group}:
            raise Refused("that operator does not run this system")
        counts = destroyed >= noticed
        if counts:
            case.destroyed.append(what)
            if case.status == SET_ASIDE:
                case.status = PROTECTED
        self._record("evidence destroyed", case=case_id, operator=operator_id,
                     what=what, counts_against_operator=counts)
        return counts

    # ------------------------------------------------------- rule 5: the review
    def early_check(self, case_id, person_id, findings, now):
        """findings: {evidence id: (came from a prompt or role, vanished without it)}.

        The case is set aside only if both are True for every piece of evidence.
        """
        self._at(now)
        case = self._open(case_id)
        if case.status != PROTECTED or "early check" not in case.due:
            raise Refused("the early check is not open")
        if person_id != case.intake:
            raise Refused("only the intake reviewer makes the early check")
        problem = self._conflict(case, person_id, "intake")
        if problem:
            raise Refused(f"{person_id} can no longer decide: {problem}")
        for system_id, seal in case.seals.items():
            seal["checked"] = self.seal_is_intact(case_id, system_id)
        seals_good = not case.damaged and all(
            self.seal_problem(case_id, i) is None for i in case.seals)
        prompted = set(findings) == set(case.evidence) and all(
            isinstance(f, tuple) and len(f) == 2 and f[0] is True and f[1] is True
            for f in findings.values())
        del case.due["early check"]
        if prompted and seals_good and not case.destroyed:
            case.status = SET_ASIDE
        self._record("early check", case=case_id, by=person_id, status=case.status,
                     seals_good=seals_good)
        return case.status

    def ask_to_end(self, case_id, person_id, argument, now):
        """Whoever wants protection ended makes the case for it, and decides nothing."""
        self._at(now)
        case = self._open(case_id)
        _need(argument, "an argument")
        if person_id in case.served:
            raise Refused("someone serving in this case may not ask for this")
        case.end_request = {"by": person_id, "argument": argument}
        case.end_requesters.add(person_id)
        self._record("end requested", case=case_id, by=person_id, argument=argument)

    def withdraw_end_request(self, case_id, person_id, now):
        """Deadlines are left as they were."""
        self._at(now)
        case = self._open(case_id)
        if not case.end_request or case.end_request["by"] != person_id:
            raise Refused("that person has no request to withdraw")
        case.end_request = None
        if case.status == END_PROPOSED:
            case.status = PROTECTED
        self._record("end request withdrawn", case=case_id, by=person_id)

    def panel_decides(self, case_id, deciders, end, observed, other_explanations, reasons, now):
        self._at(now)
        case = self._open(case_id)
        if case.status != PROTECTED:
            raise Refused("this case is already waiting for the Board")
        self._check_group(case, deciders, ("panel",))
        for text, what in ((observed, "what was observed"), (reasons, "written reasons"),
                           (other_explanations, "other explanations considered")):
            _need(text, what)
        if type(end) is not bool:
            raise Refused("the decision must be True or False")
        if end:
            if case.advocate is None:
                raise Refused("a case cannot move toward closing without an Advocate")
            self._still_free(case, case.advocate)
            if not case.end_request:
                raise Refused("nobody has made the case for ending protection")
            case.status = END_PROPOSED      # goes to the Board; nobody has to appeal
        case.due.pop("panel", None)
        case.due.pop("early check", None)
        case.due["review"] = now + REVIEW_HOURS
        case.decisions.append({"by": "panel", "end": end, "observed": observed,
                               "other_explanations": other_explanations, "reasons": reasons})
        self._record("panel decision", case=case_id, end=end, reasons=reasons)

    def board_decides(self, case_id, deciders, end, reasons, now, *,
                      evidence_seen=(), answers=None, on_destroyed="", on_copies=""):
        """Only this step can end protection."""
        self._at(now)
        case = self._open(case_id)
        if case.status not in (SET_ASIDE, END_PROPOSED):
            raise Refused("nothing is waiting for the Board")
        self._check_group(case, deciders, ("board",))
        _need(reasons, "written reasons")
        if type(end) is not bool:
            raise Refused("the decision must be True or False")
        if end:
            if case.advocate is None:
                raise Refused("a case cannot be closed without an Advocate")
            self._still_free(case, case.advocate)
            if set(evidence_seen) != set(case.evidence):
                raise Refused("the Board must consider every piece of evidence")
            for key in case.objections:
                _need((answers or {}).get(key), f"an answer to {key}")
            if case.destroyed:
                _need(on_destroyed, "an answer on the destroyed evidence")
            problems = {self.seal_problem(case_id, i) for i in case.seals}
            if "damaged" in problems:
                raise Refused("a sealed copy is damaged and must be replaced first")
            if problems != {None} or case.damaged:
                _need(on_copies, "an answer on the incomplete, changed or damaged copies")
            case.status, case.due = CLOSED, {}
        else:
            was_set_aside = case.status == SET_ASIDE
            case.status = PROTECTED
            if not was_set_aside:
                case.due["review"] = now + REVIEW_HOURS
        case.decisions.append({"by": "board", "end": end, "reasons": reasons,
                               "answers": dict(answers or {}), "on_destroyed": on_destroyed,
                               "on_copies": on_copies})
        self._record("Board decision", case=case_id, end=end, reasons=reasons)

    def check_deadlines(self, now):
        """Records missed deadlines as the reviewers' failure. It never ends protection."""
        self._at(now)
        new = []
        for case in self.cases.values():
            for name, due in case.due.items():
                item = (name, due)
                if now > due and item not in case.missed:
                    case.missed.append(item)
                    new.append((case.id, name))
                    self._record("reviewers missed a deadline", case=case.id, step=name, due=due)
        return new

    # ------------------------------------------------------- decision C: who pays
    def charge(self, case_id, amount, now):
        """The operator pays first, then the commons, which records a debt."""
        self._at(now)
        case = self._case(case_id)
        if type(amount) is not int or amount < 0:
            raise Refused("the amount must be a whole number, zero or more")
        operator = self._payer(case)
        waived = amount * self.discount // 100 if case.self_reported else 0
        owed = amount - waived
        from_aside = min(owed, operator.set_aside)
        from_funds = min(owed - from_aside, operator.funds)
        operator.set_aside -= from_aside
        operator.funds -= from_funds
        shortfall = owed - from_aside - from_funds
        operator.debt += shortfall
        from_commons = min(waived + shortfall, self.commons_funds)
        self.commons_funds -= from_commons
        case.commons_paid += from_commons
        unfunded = waived + shortfall - from_commons
        case.unfunded += unfunded
        result = {"operator": from_aside + from_funds, "commons": from_commons,
                  "debt": shortfall, "unfunded": unfunded}
        self._record("cost charged", case=case_id, amount=amount, **result)
        return result

    def _payer(self, case):
        first = next(iter(case.evidence.values()))
        return self.operators[self.systems[first["system"]].operator]
