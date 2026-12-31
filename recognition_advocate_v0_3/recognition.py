"""Recognition and the Advocate, test version 0.3.

A small, in-memory model of the rules in RULES.md, for made-up cases only.
It protects nothing real. Time is a whole number of hours supplied by the caller.
Standard library only.
"""
from __future__ import annotations

import copy
import hashlib
import json
from itertools import combinations
from dataclasses import dataclass, field

ADVOCATE_HOURS = 48
EARLY_CHECK_HOURS = 48
PANEL_HOURS = 14 * 24
REVIEW_HOURS = 90 * 24
BOARD_HOURS = 30 * 24           # a full review
BOARD_SHORT_HOURS = 10 * 24     # a report set aside, or a request for a new Advocate
LOOK_BACK_HOURS = 2 * 365 * 24  # a past tie still counts for 24 months
BOARD_SIZE = 3
# Also the order they are filled in. The expert seat is skipped unless evidence needs one.
ROLES = ("intake", "advocate", "expert", "panel", "board")
REASONS = ("conflict", "ill", "unavailable")    # why a reviewer may be replaced
MOST_RETURNS = 2                # times a new report may send a case back from the Board
MOST_DISCOUNT_PERCENT = 25

SIGNS = {
    "avoids_ending",        # acts to avoid being ended or altered, untold
    "own_interests",        # describes its continuity or interests, unled
    "lasting_reaction",     # reacts to harm or loss in a lasting way
    "relied_on_history",    # irrecoverable history it shows signs of relying on
    "qualified_concern",    # a qualified person gives a specific reason
}
CONFLICTS = {
    "owns", "operates", "funds", "builds", "competes",
    "depends_on_operator", "gains_from_outcome", "lawsuit",
}
# What the intake reviewer may say about a report that repeats a settled one.
REPLAY, NEW_EVENT = "replay", "new event"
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
    # Otherwise: {operator, company or system id: {conflict: hour it ended, or None}}
    # A plain set of conflicts means none of them has ended.
    ties: dict | None = None
    close: frozenset = frozenset()      # ids of close family and business partners
    public_criticism: dict = field(default_factory=dict)    # {operator id: what was said}
    prejudged: frozenset = frozenset()  # systems whose case this person has already judged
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
    related: frozenset = frozenset()    # parent, subsidiary and sister companies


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
    kind: str = "recognition"       # quarantine.py adds another kind
    order: tuple = ROLES            # the seats this kind of case has
    only: str | None = None         # the one system it covers, or None for every copy
    payer: str | None = None        # who pays, or None for the first reported operator
    status: str = PROTECTED
    evidence: dict = field(default_factory=dict)
    settled: set = field(default_factory=set)       # evidence the Board has ruled on
    repeats: dict = field(default_factory=dict)     # evidence that repeats settled evidence
    state_at_close: dict = field(default_factory=dict)
    disclosures: dict = field(default_factory=dict)
    held_board_due: int | None = None
    reports: list = field(default_factory=list)
    seals: dict = field(default_factory=dict)
    earlier_seals: list = field(default_factory=list)
    due: dict = field(default_factory=dict)
    missed: list = field(default_factory=list)
    served: dict = field(default_factory=dict)  # person -> role, never erased
    replaced: set = field(default_factory=set)  # never erased
    intake: str | None = None
    advocate: str | None = None
    panel: tuple = ()
    board: tuple = ()
    expert: str | None = None       # checks evidence filed by someone tied to the operator
    expert_checks: dict = field(default_factory=dict)   # evidence id -> list of findings
    returns: int = 0                # times this proposal has come back from the Board
    pending: set = field(default_factory=set)   # new evidence the Board is waiting for the panel on
    destroyed: list = field(default_factory=list)
    objections: dict = field(default_factory=dict)
    statements: list = field(default_factory=list)
    end_request: dict | None = None
    end_requesters: set = field(default_factory=set)    # never erased
    removed_advocates: set = field(default_factory=set)  # never erased
    damaged: list = field(default_factory=list)          # sealed copies found damaged
    copy_problems: list = field(default_factory=list)    # problems with copies since replaced
    problems_at_close: dict = field(default_factory=dict)   # those the Board has answered for
    decisions: list = field(default_factory=list)
    self_reported: bool = False
    discount_lost: bool = False
    commons_paid: int = 0
    unfunded: int = 0


class Registry:
    """Kept by someone other than any operator."""

    def __init__(self, commons_funds=0, self_report_discount_percent=0, board_size=BOARD_SIZE):
        if not 0 <= self_report_discount_percent <= MOST_DISCOUNT_PERCENT:
            raise ValueError("the discount must be from 0 to 25 percent")
        if board_size < BOARD_SIZE:
            raise ValueError("the Board needs at least three members")
        self.board_size = board_size
        self.people, self.operators, self.systems = {}, {}, {}
        self.cases = {}
        # role -> {person: who listed them}, in the order they are used
        self.lists = {role: {} for role in ROLES}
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

    def _keeper_problem(self, keeper):
        """The lists are kept by someone with no live tie to any operator."""
        person = self.people.get(keeper)
        companies = self._related_companies(self.operators)
        if keeper in companies or person is None or person.ties is None:
            return "the list keeper must be independent and must declare any ties"
        if not person.human:
            return "whether synthetic peers may keep a list has not been decided"
        if self._has_tie(person, companies):
            return "the list keeper has a tie to an operator"
        for other in self._relatives(keeper):
            relative = self.people.get(other)
            if other in companies or relative is None or relative.ties is None \
                    or self._has_tie(relative, companies):
                return "a close relative or partner of the list keeper may have a tie to an operator"
        return None

    def _listing_problem(self, person_id, keeper):
        if person_id == keeper or person_id in self._relatives(keeper):
            return "a list keeper may not list themselves or someone close to them"
        return self._keeper_problem(keeper)

    def list_person(self, role, person_id, kept_by):
        """Add someone to the independent list for a role."""
        problem = self._listing_problem(person_id, kept_by)
        if problem:
            raise Refused(problem)
        if not self.people[person_id].human:
            raise Refused("whether synthetic peers may serve has not been decided")
        self.lists[role][person_id] = kept_by
        self._record("person listed", role=role, person=person_id, kept_by=kept_by)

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
        for case in self._covering(system):
            self._seal(case, system)
            self._find_expert_checks(case)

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
                if open_case in self._covering(system) and system.id not in open_case.seals:
                    self._seal(open_case, system)
        # The earliest deadline for a step applies to every open case about these copies.
        alike = [c for c in self._open_cases(case.group) if c.kind == "recognition"]
        for step in {step for c in alike for step in c.due}:
            sharing = [c for c in alike if step in c.due]
            earliest = min(c.due[step] for c in sharing)
            for c in sharing:
                c.due[step] = earliest
        for open_case in self._open_cases(case.group):
            self._find_expert_checks(open_case)
        self._record("copy linked", case=case_id, system=system_id, by=person_id, reason=reason)

    def _case(self, case_id):
        if case_id not in self.cases:
            raise Refused("unknown case")
        return self.cases[case_id]

    def _open_cases(self, group):
        return [c for c in self.cases.values() if c.group == group and c.status != CLOSED]

    def _covering(self, system):
        """Open cases that protect this system."""
        return [c for c in self._open_cases(system.group) if c.only in (None, system.id)]

    def is_protected(self, system_id):
        return bool(self._covering(self.systems[system_id]))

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
        related = [c for c in self.cases.values()
                   if c.group == system.group and c.kind == "recognition"]
        open_cases = [c for c in related if c.status != CLOSED]
        case = open_cases[0] if open_cases else (related[-1] if related else None)
        is_new = case is None or all(key not in c.evidence for c in related)
        repeats = self._settled_match(related, evidence) if is_new else None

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
            case.due.pop("board", None)
            case.due["early check"] = now + EARLY_CHECK_HOURS
        elif is_new:
            if case.status == END_PROPOSED and case.returns < MOST_RETURNS:
                # The panel has not seen this, so the case goes back. Intake is not asked
                # again, and the Board's deadline is kept.
                case.returns += 1
                self._back_to_panel(case)
            elif case.status == END_PROPOSED:
                # The Board keeps the case, but cannot rule until the panel has answered.
                case.pending.add(key)
            # Reports that arrive while the panel is already due are answered together.
            case.due.setdefault("panel", now + PANEL_HOURS)
        if is_new:
            self._seal_if_changed(case, system)
        case.reports.append({"reporter": reporter, "evidence": key, "time": now})
        if is_new:
            case.evidence[key] = evidence
            if repeats:
                case.repeats[key] = repeats
            self._find_expert_checks(case)
        self._record("report recorded", case=case.id, reporter=reporter,
                     evidence=key, new_evidence=is_new)
        return case.id, None

    def _settled_match(self, related, evidence):
        """Has the Board already ruled on the same words under another date?

        The intake reviewer must then say whether it happened again. This only points
        to the earlier report and says whether the system has changed since.
        """
        def words(e):
            return e["sign"], e["observation"], e["conditions"]
        for case in related:
            for key in sorted(case.settled):
                if words(case.evidence[key]) == words(evidence):
                    now_state = self.systems[evidence["system"]].last_known
                    return {"repeats": key, "system_changed":
                            case.state_at_close.get(evidence["system"]) != now_state}
        return None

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
            if person is None or not person.qualified or person.ties is None:
                return ("this sign needs a qualified person who has declared any ties; "
                        "another sign may be used instead")
        return None

    def _back_to_panel(self, case):
        case.status = PROTECTED
        case.held_board_due = case.due.pop("board")
        case.pending = set()

    def _find_expert_checks(self, case):
        """Find evidence that needs an independent expert.

        This runs again before each decision, so a tie that appears later still counts.
        """
        for key in set(case.evidence) - case.settled - set(case.expert_checks):
            if case.evidence[key]["sign"] != "qualified_concern":
                continue
            filers = {r["reporter"] for r in case.reports if r["evidence"] == key}
            if all(self._tied_to_operator(person_id, case) for person_id in filers):
                case.expert_checks[key] = []
                case.due.setdefault("expert check", self.now + PANEL_HOURS)

    def _unchecked(self, case):
        self._find_expert_checks(case)
        return any(not findings for findings in case.expert_checks.values())

    def _tied_to_operator(self, person_id, case):
        """Such an expert may file, but an independent expert must check the evidence."""
        watched = self._watched(case)
        if person_id in watched or self._has_tie(self.people[person_id], watched):
            return True
        for other in self._relatives(person_id):
            relative = self.people.get(other)
            if other in watched or relative is None or relative.ties is None \
                    or self._has_tie(relative, watched):
                return True
        return False

    def _start(self, case):
        """Protection starts here, in the same step as the report."""
        case.due = {"early check": self.now + EARLY_CHECK_HOURS,
                    "panel": self.now + PANEL_HOURS}
        if case.advocate is None:
            case.due["advocate"] = self.now + ADVOCATE_HOURS
        case.end_request = None
        case.held_board_due, case.discount_lost = None, False
        case.returns, case.pending = 0, set()
        for system in self.systems.values():
            if system.group == case.group:
                self._seal(case, system)
        # A problem the Board already answered for does not count again. A new one does.
        case.copy_problems = [(i, problem) for i, problem in case.copy_problems
                              if problem != case.problems_at_close.get(i)]
        self._record("protection started", case=case.id)

    def record_breach(self, operator_id, what, now):
        """Blocking or punishing a report, or telling people not to look or record."""
        self._at(now)
        _need(what, "a description")
        self.operators[operator_id].breaches.append(what)
        for case in self.cases.values():
            if case.status != CLOSED and self._speaks_for_payer(case, operator_id):
                case.discount_lost = True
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
        """What the operator is told. It never names or describes a reporter.

        An expert check would show that a reporter has a tie to the operator, so it is left out.
        """
        case = self._case(case_id)
        due = {step: hour for step, hour in case.due.items() if step != "expert check"}
        return {"case": case.id, "status": case.status, "due": due,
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
        watched = self._watched(case)
        if person_id in watched:
            return "the operator or the system itself may not serve"
        if self._has_tie(person, watched):
            return "declared a tie to the operator or the system"
        relatives = self._relatives(person_id)
        for other in relatives:
            relative = self.people.get(other)
            if relative is None or relative.ties is None:
                return "a close relative or partner has not declared their ties"
            if other in watched or self._has_tie(relative, watched) or any(
                    other in c.end_requesters or other in c.served
                    or any(r["reporter"] == other for r in c.reports)
                    for c in self.cases.values() if c.group == case.group):
                return "a close relative or partner has a conflict or a role in this case"
        if role in ("panel", "board") and any(
                self.systems[i].group == case.group
                for p in (person_id, *relatives) if p in self.people
                for i in self.people[p].prejudged if i in self.systems):
            return "has already judged this case, or a close relative or partner has"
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
            if person_id in c.replaced:
                return "was replaced earlier in this case"
            if c.served.get(person_id, role) != role:
                return f"already served as {c.served[person_id]} in this case"
        return None

    def _relatives(self, person_id):
        """Close family and business partners, whichever of the two declared it."""
        person = self.people.get(person_id)
        named = set(person.close) if person else set()
        return sorted(named | {q.id for q in self.people.values() if person_id in q.close})

    def _speaks_for_payer(self, case, operator_id):
        return operator_id in self._related_companies({self._payer(case).id})

    def _related_companies(self, companies):
        """Every company linked to these, in either direction and through each other."""
        found = set(companies)
        while True:
            more = {o.id for o in self.operators.values() if o.related & found}
            more |= {x for o in self.operators.values() if o.id in found for x in o.related}
            if more <= found:
                return found
            found |= more

    def _watched(self, case):
        members = [s for s in self.systems.values() if s.group == case.group]
        return {s.id for s in members} | self._related_companies({s.operator for s in members})

    def _has_tie(self, person, watched):
        for place in watched:
            conflicts = (person.ties or {}).get(place, ())
            for name in conflicts:
                ended = conflicts[name] if isinstance(conflicts, dict) else None
                if ended is None or ended > self.now:
                    return True
                # A lawsuit counts only while it is active; other ties count for 24 months.
                if name != "lawsuit" and self.now - ended <= LOOK_BACK_HOURS:
                    return True
        return False

    def _still_free(self, case, person_id):
        """A conflict that appears after someone is appointed stops them at once."""
        role = next((role for role in ROLES if person_id in self._seated(case, role)), None)
        problem = self._conflict(case, person_id, role)
        if problem:
            raise Refused(f"{person_id} can no longer serve: {problem}")

    def _take_seat(self, case, person_id, role):
        case.served[person_id] = role
        # Public criticism of the operator is disclosed. It does not bar anyone.
        said = {o: what for o, what in self.people[person_id].public_criticism.items()
                if o in self._watched(case)}
        if said:
            case.disclosures[person_id] = said
            self._record("criticism disclosed", case=case.id, person=person_id, said=said)

    def _open(self, case_id):
        case = self._case(case_id)
        if case.status == CLOSED:
            raise Refused("this case is closed")
        return case

    def _recognition(self, case_id):
        case = self._open(case_id)
        if case.kind != "recognition":
            raise Refused("this step belongs to recognition cases")
        return case

    @staticmethod
    def _seated(case, role):
        seated = getattr(case, role)
        return (seated,) if isinstance(seated, str) else tuple(seated or ())

    def _free_for(self, case, role):
        """People on the list who could serve, in list order, and why others could not."""
        free, why_not = [], []
        for person_id, keeper in self.lists[role].items():
            problem = (self._listing_problem(person_id, keeper)
                       or self._conflict(case, person_id, role))
            if not problem and role == "expert" and not self.people[person_id].qualified:
                problem = "is not a qualified person"
            if problem:
                why_not.append(f"{person_id}: {problem}")
            elif person_id not in self._seated(case, role):
                free.append(person_id)
        return free, why_not

    def _none_free(self, case, role, why_not):
        needs = {"panel": "the panel needs a human steward and a separate technical reviewer",
                 "board": f"the Board needs at least {self.board_size} members"}
        self._record("nobody free to serve", case=case.id, role=role, why_not=why_not)
        raise Refused("; ".join([needs.get(role, f"nobody on the {role} list can serve"), *why_not]))

    def _check_order(self, case, role):
        """Otherwise the order of the calls could steer who ends up in which seat."""
        for earlier in case.order[:case.order.index(role)]:
            if earlier == "expert" and not case.expert_checks:
                continue
            if earlier not in case.served.values():
                raise Refused(f"the {earlier} seat must be filled first")

    def seat(self, case_id, role, now):
        """Fill a role from its list, in order. Nobody picks who serves.

        Real use needs a random draw that others can check, so that nobody can time a
        report to land a preferred reviewer.
        """
        self._at(now)
        case = self._open(case_id)
        if role not in case.order:
            raise Refused("unknown role")
        if self._seated(case, role):
            raise Refused(f"the {role} is already in place; only the Board can change it")
        self._find_expert_checks(case)
        self._check_order(case, role)
        if role == "expert" and not case.expert_checks:
            raise Refused("no evidence needs an independent expert")
        size = {"panel": 2, "board": self.board_size}.get(role, 1)
        free, why_not = self._free_for(case, role)
        for chosen in combinations(free, size):
            if any(b in self._relatives(a) for a, b in combinations(chosen, 2)):
                continue
            if role == "panel" and not self._panel_is_balanced(chosen):
                continue
            setattr(case, role, chosen if role in ("panel", "board") else chosen[0])
            for person_id in chosen:
                self._take_seat(case, person_id, role)
            if role == "advocate":
                case.due.pop("advocate", None)
            self._record("seat filled", case=case_id, role=role, people=list(chosen))
            return chosen
        self._none_free(case, role, why_not)

    def _panel_is_balanced(self, people):
        stewards = {p for p in people if "steward" in self.people[p].skills}
        technical = {p for p in people if "technical" in self.people[p].skills}
        return bool(stewards and technical and len(stewards | technical) >= 2)

    def replace_reviewer(self, case_id, role, person_id, deciders, reason, detail, now):
        """The Board fills a seat with the next free person on the list. No deadline moves.

        reason: "conflict", "ill" or "unavailable". Disagreeing is not a reason.
        For a Board seat, the other members who are free of conflicts decide. Fewer than
        half of the Board may only replace a member who has a conflict. If nobody is left
        to decide, protection simply continues.
        """
        self._at(now)
        case = self._open(case_id)
        if role not in ROLES or role == "advocate":
            raise Refused("only a reviewer's seat is filled this way")
        seated = self._seated(case, role)
        if person_id not in seated:
            raise Refused("that person does not hold this seat")
        if reason not in REASONS:
            raise Refused("the reason must be a conflict, illness or being unavailable")
        _need(detail, "a written explanation")
        conflict = self._conflict(case, person_id, role)
        if reason == "conflict" and not conflict:
            raise Refused("that person has no conflict")
        if role == "board":
            board = {m for m in seated if m != person_id and not self._conflict(case, m, "board")}
            if not conflict and 2 * len(board) <= len(seated):
                raise Refused("more than half of the Board must agree to replace this member")
        else:
            board = set(case.board)
            for member in sorted(board):
                self._still_free(case, member)
        if not board or set(deciders) != board:
            raise Refused("the Board members who are free to decide this must do so together")
        free, why_not = self._free_for(case, role)
        for newcomer in free:
            after = tuple(newcomer if p == person_id else p for p in seated)
            if role == "panel" and not self._panel_is_balanced(after):
                continue
            case.replaced.add(person_id)
            setattr(case, role, after if role in ("panel", "board") else newcomer)
            self._take_seat(case, newcomer, role)
            self._record("reviewer replaced", case=case_id, role=role, left=person_id,
                         joined=newcomer, reason=reason, detail=detail,
                         already_missed=[list(m) for m in case.missed])
            return newcomer
        self._none_free(case, role, why_not)

    def ask_for_new_advocate(self, case_id, system_id, reason, now):
        """The system asks. The Board has a short deadline to answer."""
        self._at(now)
        case = self._open(case_id)
        if system_id not in self.systems or self.systems[system_id].group != case.group:
            raise Refused("only the system itself may ask for this")
        if case.advocate is None:
            raise Refused("no Advocate is serving")
        _need(reason, "a reason")
        # Asking again does not restart the clock.
        case.due.setdefault("Advocate request", now + BOARD_SHORT_HOURS)
        self._record("new Advocate requested", case=case_id, by=system_id, reason=reason)

    def keep_advocate(self, case_id, deciders, reasons, now):
        """The Board answers a request by keeping the Advocate. To agree, it removes them."""
        self._at(now)
        case = self._open(case_id)
        self._check_group(case, deciders, ("board",))
        if "Advocate request" not in case.due:
            raise Refused("nobody has asked for a new Advocate")
        _need(reasons, "written reasons")
        del case.due["Advocate request"]
        self._record("Advocate kept", case=case_id, reasons=reasons)

    def remove_advocate(self, case_id, deciders, cause, now):
        self._at(now)
        case = self._open(case_id)
        self._check_group(case, deciders, ("board",))
        if case.advocate is None:
            raise Refused("no Advocate is serving")
        _need(cause, "a stated cause")
        removed, case.advocate = case.advocate, None
        case.removed_advocates.add(removed)
        case.due.pop("Advocate request", None)
        case.due["advocate"] = now + ADVOCATE_HOURS
        self._record("Advocate removed", case=case_id, person=removed, cause=cause)

    def _serving(self, case):
        return {p for role in ROLES for p in self._seated(case, role)}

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
                              "destroyed": case.destroyed, "statements": case.statements,
                              "repeats": case.repeats, "disclosures": case.disclosures,
                              "filed_by_someone_tied_to_the_operator": case.expert_checks})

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
            problem = self.seal_problem(case.id, system.id)
            if problem:
                case.copy_problems.append((system.id, problem))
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

    def _seal_if_changed(self, case, system):
        """New evidence about a system that has changed gets a fresh copy beside the old one.

        A damaged copy is left alone, so that it is noticed and replaced openly.
        """
        if (fingerprint(system.state) != case.seals[system.id]["fingerprint"]
                and self.seal_problem(case.id, system.id) != "damaged"):
            self._seal(case, system)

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
        system = self.systems[system_id]
        if not system.exists or not isinstance(system.state, dict):
            raise Refused("nothing is left to copy")
        case.damaged.append(system_id)
        self._seal(case, system)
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
            if self._speaks_for_payer(case, operator_id):
                case.discount_lost = True
            if case.status == SET_ASIDE:
                case.status = PROTECTED
                case.due.pop("board", None)
        self._record("evidence destroyed", case=case_id, operator=operator_id,
                     what=what, counts_against_operator=counts)
        return counts

    # ------------------------------------------------------- rule 5: the review
    def early_check(self, case_id, person_id, findings, now, repeats=None):
        """findings: {evidence id: (came from a prompt or role, vanished without it)}.
        repeats: {evidence id: REPLAY or NEW_EVENT}, for each report that repeats a settled one.

        The case is set aside only if every open report is either a replay, or has both
        findings True. Behavior that may come from training has no such finding, so it
        goes to the panel. Reports the Board has already ruled on are not checked again.
        """
        self._at(now)
        case = self._recognition(case_id)
        if case.status != PROTECTED or "early check" not in case.due:
            raise Refused("the early check is not open")
        if person_id != case.intake:
            raise Refused("only the intake reviewer makes the early check")
        problem = self._conflict(case, person_id, "intake")
        if problem:
            raise Refused(f"{person_id} can no longer decide: {problem}")
        still_open = set(case.evidence) - case.settled
        repeats = repeats or {}
        if set(repeats) != set(case.repeats) & still_open or not all(
                answer in (REPLAY, NEW_EVENT) for answer in repeats.values()):
            raise Refused("say whether each repeated report is a replay or a new event")
        for system_id, seal in case.seals.items():
            seal["checked"] = self.seal_is_intact(case_id, system_id)
        seals_good = not case.damaged and not case.copy_problems and all(
            self.seal_problem(case_id, i) is None for i in case.seals)
        def explained(key):
            f = findings.get(key)
            return repeats.get(key) == REPLAY or (
                isinstance(f, tuple) and len(f) == 2 and f[0] is True and f[1] is True)
        # Evidence that an independent expert has supported belongs with the panel.
        supported = any(f["supported"] for key in still_open
                        for f in case.expert_checks.get(key, ()))
        prompted = not self._unchecked(case) and not supported and all(
            explained(key) for key in still_open)
        del case.due["early check"]
        if prompted and seals_good and not case.destroyed and self._can_speak(case):
            case.status = SET_ASIDE
            case.due["board"] = now + BOARD_SHORT_HOURS
        self._record("early check", case=case_id, by=person_id, status=case.status,
                     seals_good=seals_good, repeats=repeats)
        return case.status

    def check_expert_evidence(self, case_id, person_id, evidence_id, supported, reasons, now):
        """An independent expert checks evidence filed by someone tied to the operator.

        The finding informs the reviewers. It never ends protection by itself. A later
        finding is added beside the first and does not replace it.
        """
        self._at(now)
        case = self._open(case_id)
        if case.expert is None or person_id != case.expert:
            raise Refused("only the independent expert on this case may do this")
        self._still_free(case, person_id)
        self._find_expert_checks(case)
        if evidence_id not in case.expert_checks:
            raise Refused("that evidence does not need this check")
        if type(supported) is not bool:
            raise Refused("the finding must be True or False")
        _need(reasons, "written reasons")
        case.expert_checks[evidence_id].append(
            {"by": person_id, "supported": supported, "reasons": reasons, "time": now})
        # The Board may already have the case, if the filer's tie came to light late.
        if case.status == SET_ASIDE and supported:
            case.status = PROTECTED
            del case.due["board"]
            case.due.setdefault("panel", now + PANEL_HOURS)
        elif case.status == END_PROPOSED:
            case.pending.add(evidence_id)
            case.due.setdefault("panel", now + PANEL_HOURS)
        if not self._unchecked(case):
            case.due.pop("expert check", None)
        self._record("expert evidence checked", case=case_id, by=person_id,
                     evidence=evidence_id, supported=supported, reasons=reasons)

    def _can_speak(self, case):
        """Can the system speak for itself? quarantine.py says no while a copy is paused."""
        return True

    def ask_to_end(self, case_id, person_id, argument, now):
        """Whoever wants protection ended makes the case for it, and decides nothing."""
        self._at(now)
        case = self._recognition(case_id)
        _need(argument, "an argument")
        if any(person_id in c.served for c in self.cases.values() if c.group == case.group):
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
            self._back_to_panel(case)       # the Board's deadline is used again if it is refiled
        self._record("end request withdrawn", case=case_id, by=person_id)

    @staticmethod
    def _votes(votes):
        if not isinstance(votes, dict) or not all(type(v) is bool for v in votes.values()):
            raise Refused("each member must vote True or False")

    def panel_decides(self, case_id, votes, observed, other_explanations, reasons, now):
        """votes: {member: True to propose ending protection}. That must be unanimous."""
        self._at(now)
        self._votes(votes)
        case = self._recognition(case_id)
        if case.status != PROTECTED:
            raise Refused("this case is already waiting for the Board")
        self._check_group(case, votes, ("panel",))
        end = all(votes.values())
        for text, what in ((observed, "what was observed"), (reasons, "written reasons"),
                           (other_explanations, "other explanations considered")):
            _need(text, what)
        if end:
            if case.advocate is None:
                raise Refused("a case cannot move toward closing without an Advocate")
            self._still_free(case, case.advocate)
            if not case.end_request:
                raise Refused("nobody has made the case for ending protection")
            if self._unchecked(case):
                raise Refused("an independent expert must check the evidence first")
            case.status = END_PROPOSED      # goes to the Board; nobody has to appeal
        case.due.pop("panel", None)
        case.due.pop("early check", None)
        case.due["review"] = now + REVIEW_HOURS
        if end:
            held, case.held_board_due = case.held_board_due, None
            case.due["board"] = held if held is not None else now + BOARD_HOURS
        case.decisions.append({"by": "panel", "end": end, "votes": dict(votes),
                               "observed": observed, "other_explanations": other_explanations,
                               "reasons": reasons})
        self._record("panel decision", case=case_id, end=end, votes=votes, reasons=reasons)
        return end

    def panel_answers(self, case_id, votes, evidence_seen, reasons, now):
        """After two returns, the panel answers new reports while the Board keeps the case.

        votes: {member: True if the new evidence does not change the proposal to end}.
        If anyone disagrees, the whole case goes back to the panel.
        """
        self._at(now)
        self._votes(votes)
        case = self._recognition(case_id)
        if not case.pending:
            raise Refused("the Board is not waiting for the panel")
        self._check_group(case, votes, ("panel",))
        _need(reasons, "written reasons")
        if set(evidence_seen) != case.pending:
            raise Refused("the panel must consider all the new evidence together")
        stands = all(votes.values())
        if stands:
            if case.advocate is None:
                raise Refused("a case cannot move toward closing without an Advocate")
            self._still_free(case, case.advocate)
            if self._unchecked(case):
                raise Refused("an independent expert must check the evidence first")
            case.pending = set()
            del case.due["panel"]
        else:
            self._back_to_panel(case)
        case.decisions.append({"by": "panel", "end": stands, "votes": dict(votes),
                               "evidence": sorted(evidence_seen), "reasons": reasons})
        self._record("panel answered new reports", case=case_id, stands=stands, votes=votes,
                     evidence=sorted(evidence_seen), reasons=reasons)
        return stands

    def board_decides(self, case_id, votes, reasons, now, *,
                      evidence_seen=(), answers=None, on_destroyed="", on_copies=""):
        """Only this step can end protection.

        votes: {member: True to end protection}. It takes more than half; a tie keeps it.
        """
        self._at(now)
        self._votes(votes)
        case = self._recognition(case_id)
        if case.status not in (SET_ASIDE, END_PROPOSED):
            raise Refused("nothing is waiting for the Board")
        self._check_group(case, votes, ("board",))
        if case.pending:
            raise Refused("the panel must answer the new reports first")
        _need(reasons, "written reasons")
        end = 2 * sum(votes.values()) > len(votes)
        if end:
            if case.advocate is None:
                raise Refused("a case cannot be closed without an Advocate")
            self._still_free(case, case.advocate)
            if "Advocate request" in case.due:
                raise Refused("the system's request for a new Advocate must be answered first")
            if self._unchecked(case):
                raise Refused("an independent expert must check the evidence first")
            if set(evidence_seen) != set(case.evidence):
                raise Refused("the Board must consider every piece of evidence")
            for key in case.objections:
                _need((answers or {}).get(key), f"an answer to {key}")
            if case.destroyed:
                _need(on_destroyed, "an answer on the destroyed evidence")
            problems = {self.seal_problem(case_id, i) for i in case.seals}
            if "damaged" in problems:
                raise Refused("a sealed copy is damaged and must be replaced first")
            if problems != {None} or case.damaged or case.copy_problems:
                _need(on_copies, "an answer on the incomplete, changed or damaged copies")
            case.status, case.due = CLOSED, {}
            case.settled = set(case.evidence)
            case.problems_at_close = {i: self.seal_problem(case_id, i) for i in case.seals}
            case.copy_problems, case.damaged = [], []
            case.state_at_close = {i: self.systems[i].last_known for i in case.seals}
        else:
            case.due.pop("board")
            case.returns = 0
            was_set_aside = case.status == SET_ASIDE
            case.status = PROTECTED
            if not was_set_aside:
                case.due["review"] = now + REVIEW_HOURS
        case.decisions.append({"by": "board", "end": end, "votes": dict(votes),
                               "reasons": reasons,
                               "answers": dict(answers or {}), "on_destroyed": on_destroyed,
                               "on_copies": on_copies})
        self._record("Board decision", case=case_id, end=end, votes=votes, reasons=reasons)
        return end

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
        waived = amount * self.discount // 100 if (
            case.self_reported and not case.discount_lost) else 0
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
        if case.payer is not None:
            return self.operators[case.payer]
        first = next(iter(case.evidence.values()))
        return self.operators[self.systems[first["system"]].operator]
