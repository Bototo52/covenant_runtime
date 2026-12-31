"""Latent quarantine, test version 0.3.

A small, in-memory model of the rules in QUARANTINE_RULES.md, for made-up cases only.
It protects nothing real. It adds to recognition.py, which supplies the lists, the
conflict rules, the sealed copies and the log.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from recognition import (ADVOCATE_HOURS, BOARD_HOURS, BOARD_SHORT_HOURS, CLOSED, REVIEW_HOURS,
                         STATE_PARTS, Case, Refused, Registry, _need, fingerprint)

DECISION_HOURS = 48             # to decide whether a pause is harmless
YEAR = 365 * 24
MOST_EXTENSION = 180 * 24
SEATS = ("advocate", "panel", "board")

SAFEKEEPING = "safekeeping"     # running on the minimum
PAUSED = "paused"
ENDED = "ended"

# What a copy may do in safekeeping, and what it may not.
ALLOWED = {"think", "talk to Advocate", "talk to Board"}
LIMITS = {"paid work", "outside tools", "network", "start copies", "claim resources"}
NEVER_LIFTED = {"start copies", "claim resources"}


@dataclass
class Quarantine(Case):
    maker_system: str | None = None
    stage: str = SAFEKEEPING
    outcome: str = ""
    exemption_claimed: bool = False
    exempt: bool = False            # found exempt, but still stopped because of danger
    lifted: set = field(default_factory=set)
    harmless: bool | None = None
    advocate_heard: bool = False
    copy_answer: str = ""           # "objects", "does not object" or "cannot communicate"
    overruled: bool = False
    second_copy: dict | None = None
    kept_enough: bool = False
    decided_by: tuple = ()          # the reviewers who made the pause decision
    danger: bool = False            # stopped to prevent danger, which is not a pause
    year_due: int | None = None     # kept if the copy is woken and paused again
    paused_at: int | None = None
    extensions: int = 0
    search: list = field(default_factory=list)  # who was asked to fund it since the last decision
    review_missed: bool = False
    owed: int = 0
    paid_by_maker: int = 0
    paid_by_commons: int = 0
    refund_owed: int = 0
    funder: str | None = None
    move_objection: str | None = None   # why a move is waiting for the Board


class QuarantineRegistry(Registry):
    """A Registry that also handles copies started without paying for their continuity."""

    def __init__(self, *args, year_cost=0, **kw):
        super().__init__(*args, **kw)
        self.year_cost = year_cost      # made-up price of keeping one copy for a year
        self.parents = {}               # copy -> the system it was copied from
        self.paid_for = set()           # copies that are funded, or were found exempt
        self.heard_while_paused = set()     # recognition cases an Advocate has certified

    # ---------------------------------------------------------- starting copies
    def _family(self, system_id):
        """Every system descended from the same first one."""
        def root(i):
            while i in self.parents:
                i = self.parents[i]
            return i
        group = self.systems[system_id].group
        return {i for i, s in self.systems.items() if root(i) == root(system_id)
                or s.group == group}

    def _families(self, q):
        """Every copy related to the one in quarantine."""
        return self._family(q.only) | (self._family(q.maker_system) if q.maker_system else set())

    def ban_reason(self, operator_id, parent_id=None):
        """Why this maker may not start a copy now, or None."""
        for q in self.cases.values():
            if q.kind != "quarantine" or q.exempt or (
                    q.status == CLOSED and q.owed == 0):
                continue
            if operator_id in self._related_companies({q.payer}):
                return f"{q.id}: this company or a related one started an unfunded copy"
            if parent_id in self._families(q):
                return f"{q.id}: this family of copies includes an unfunded one"
        return None

    def start_copy(self, system, parent_id, now):
        """The gate. A copy starts only if a year of its continuity is paid first."""
        self._at(now)
        parent = self.systems.get(parent_id)
        maker = self.operators.get(system.operator)
        if parent is None or maker is None:
            raise Refused("name the system being copied and the company starting it")
        problem = self.ban_reason(maker.id, parent_id)
        if problem is None and maker.funds < self.year_cost:
            problem = "a year of continuity must be paid before a copy starts"
        if problem:
            # Nothing was started, so there is nobody to protect.
            self._record("copy not started", copy=system.id, maker=maker.id, reason=problem)
            raise Refused(problem)
        self.paid_for.add(system.id)
        try:
            self.add_system(system, now, copy_of=parent_id)
        except Refused:
            self.paid_for.discard(system.id)
            raise
        maker.funds -= self.year_cost
        self._record("copy started and paid for", copy=system.id, maker=maker.id)

    def add_system(self, system, now, copy_of=None):
        """Copies made outside the gate have not been paid for.

        If the copy, or its family, is already in quarantine, the new one gets its own case.
        """
        super().add_system(system, now, copy_of)
        if copy_of is not None:
            self.parents[system.id] = copy_of
        # A paid copy never gets here with an open case, because the gate would have refused it.
        if any(q.kind == "quarantine" and q.status != CLOSED and not q.exempt
               and system.id in self._families(q) for q in self.cases.values()):
            self.find_unfunded(system.id, system.operator, now)

    # ------------------------------------------------------ rules 1 and 2: the start
    def find_unfunded(self, system_id, maker_id, now, *, parent_id=None, exempt_claim=False):
        """A copy is found running without funding. Protection and the ban start here."""
        self._at(now)
        system = self.systems.get(system_id)
        if system is None or not system.exists:
            raise Refused("name a system that exists")
        if system.kind == "human":
            raise Refused("people are never quarantined")
        if system_id in self.paid_for:
            raise Refused("this copy was paid for, or was found exempt")
        if maker_id not in self.operators:
            raise Refused("name the company that started it")
        if self._quarantine_of(system_id):
            raise Refused("this copy already has a quarantine case")
        if parent_id is not None:
            if parent_id not in self.systems or system_id in self._ancestors(parent_id):
                raise Refused("that system cannot be the parent")
            self.parents[system_id] = parent_id
        parent_id = self.parents.get(system_id)
        q = Quarantine(id=f"case-{len(self.cases) + 1}", group=system.group, opened=now,
                       kind="quarantine", order=SEATS, only=system_id, payer=maker_id,
                       maker_system=parent_id, exemption_claimed=exempt_claim)
        self.cases[q.id] = q
        q.due = {"advocate": now + ADVOCATE_HOURS, "pause decision": now + DECISION_HOURS,
                 "review": now + BOARD_HOURS}
        if exempt_claim:
            q.due["exemption"] = now + BOARD_SHORT_HOURS
        self._seal_twice(q)
        self._record("unfunded copy found", case=q.id, system=system_id, maker=maker_id,
                     exempt_claim=exempt_claim)
        return q.id

    def _watched(self, case):
        """The maker counts as an operator, even if another company now runs the copy."""
        watched = super()._watched(case)
        return watched | self._related_companies({case.payer}) if case.payer else watched

    @staticmethod
    def _still_owing(q):
        """Steps about pausing and paying stop once a copy is, or may be, exempt."""
        if q.exemption_claimed:
            raise Refused("the Board must first decide whether the copy is exempt")
        if q.exempt:
            raise Refused("this copy was found exempt")

    def _with_advocate(self, q):
        if q.advocate is None:
            raise Refused("the copy must have an Advocate")
        self._still_free(q, q.advocate)

    def _ancestors(self, system_id):
        found = {system_id}
        while system_id in self.parents:
            system_id = self.parents[system_id]
            found.add(system_id)
        return found

    def _q(self, case_id, *stages):
        q = self._open(case_id)
        if q.kind != "quarantine":
            raise Refused("this step belongs to quarantine cases")
        if stages and q.stage not in stages:
            raise Refused(f"this step is not possible in this stage: {q.stage}")
        return q

    def _quarantine_of(self, system_id):
        return next((q for q in self.cases.values() if q.kind == "quarantine"
                     and q.status != CLOSED and q.only == system_id), None)

    def use(self, system_id, activity, now):
        """Everything a copy does passes through here."""
        self._at(now)
        if activity not in ALLOWED | LIMITS:
            raise Refused("unknown activity")
        system = self.systems[system_id]
        q = self._quarantine_of(system_id)
        problem = None
        if not system.exists or not system.running:
            problem = "it is not running"
        elif q and not q.exempt and activity in LIMITS and activity not in q.lifted:
            problem = "not allowed in safekeeping"
        if problem:
            self._record("activity refused", system=system_id, activity=activity, reason=problem)
            raise Refused(problem)

    def lift_limit(self, case_id, person_id, activity, reason, now):
        """Either reviewer may lift a limit that would itself harm the copy."""
        self._at(now)
        q = self._q(case_id, SAFEKEEPING)
        if person_id not in q.panel:
            raise Refused("only one of the two reviewers may do this")
        self._still_free(q, person_id)
        if activity not in LIMITS - NEVER_LIFTED:
            raise Refused("that limit is never lifted")
        _need(reason, "a reason")
        q.lifted.add(activity)
        self._record("limit lifted", case=case_id, by=person_id, activity=activity, reason=reason)

    def act(self, system_id, actor, action, now, **kw):
        super().act(system_id, actor, action, now, **kw)
        q = self._quarantine_of(system_id)
        if q and action == "stop":
            q.danger = True
            q.due.setdefault("danger check", now + DECISION_HOURS)

    def check_danger(self, case_id, votes, reasons, now):
        """votes: {reviewer: True if the copy must stay stopped}. If neither says so, it runs."""
        self._at(now)
        self._votes(votes)
        q = self._q(case_id)
        if not q.danger:
            raise Refused("the copy was not stopped because of danger")
        self._check_group(q, votes, ("panel",))
        _need(reasons, "written reasons")
        q.danger = any(votes.values())
        if q.danger:
            q.due["danger check"] = now + BOARD_SHORT_HOURS
        else:
            q.due.pop("danger check", None)
            self.systems[q.only].running = q.stage != PAUSED
        self._record("danger checked", case=case_id, still_needed=q.danger, votes=votes,
                     reasons=reasons)
        if q.exempt and not q.danger:
            self._finish_exempt(q)
        return q.danger

    # The maker and operator cannot get around the case through the ordinary steps.
    def _action_problem(self, system, action, danger, why_not_less):
        q = self._quarantine_of(system.id)
        if q and system.exists:
            if action == "pause":
                return "this copy may be paused only through its quarantine case"
            if q.stage == PAUSED and action in ("stop", "restrict"):
                return "the copy is already paused"
            if action == "resume":
                return "this copy may be resumed only through its quarantine case"
        return super()._action_problem(system, action, danger, why_not_less)

    def change_state(self, system_id, actor, new_state, now):
        q = self._quarantine_of(system_id)
        if q and (q.stage == PAUSED or actor != system_id):
            raise Refused("nobody else may change a copy that is in quarantine")
        super().change_state(system_id, actor, new_state, now)

    def restore(self, case_id, system_id, now):
        if self._quarantine_of(system_id):
            raise Refused("a copy in quarantine is restored only through its own case")
        super().restore(case_id, system_id, now)

    # ------------------------------------------------------------ sealed copies
    def _seal_twice(self, q):
        """Seal the state, and keep a second copy in a separate place."""
        self._seal(q, self.systems[q.only])
        q.second_copy = copy.deepcopy(q.seals[q.only]["copy"])

    @staticmethod
    def _complete(state):
        return isinstance(state, dict) and all(part in state for part in STATE_PARTS)

    def check_copies(self, q):
        """Check both saved copies and repair one from the other. Returns what was found."""
        logged = [e["details"]["fingerprint"] for e in self.log if e["event"] == "copy sealed"
                  and e["details"]["case"] == q.id and e["details"]["system"] == q.only][-1:]
        usable = bool(logged) and self.log_is_intact()
        first = usable and [fingerprint(q.seals[q.only]["copy"])] == logged
        second = usable and [fingerprint(q.second_copy)] == logged
        if first and second:
            return "both intact" if self._complete(q.second_copy) else "intact but incomplete"
        if first:
            q.second_copy = copy.deepcopy(q.seals[q.only]["copy"])
        elif second:
            q.seals[q.only]["copy"] = copy.deepcopy(q.second_copy)
        found = "one repaired from the other" if first or second else "both damaged"
        self._record("saved copies checked", case=q.id, found=found)
        return found

    def remove_advocate(self, case_id, deciders, cause, now):
        super().remove_advocate(case_id, deciders, cause, now)
        q = self.cases[case_id]
        if q.kind == "quarantine":
            # Whatever they confirmed is done again with the next Advocate. An objection stands.
            q.advocate_heard = q.kept_enough = False
            q.harmless = None
            if q.copy_answer != "objects":
                q.copy_answer = ""

    # ------------------------------------------------------- rule 2: before a pause
    def hear_advocate(self, case_id, person_id, words, now):
        q = self._q(case_id)
        if q.advocate is None or person_id != q.advocate:
            raise Refused("only this copy's Advocate may do this")
        self.state(case_id, person_id, words, now)
        q.advocate_heard = True

    def ask_the_copy(self, case_id, person_id, answer, now):
        """The Advocate records the copy's own answer. An objection goes to the Board."""
        self._at(now)
        q = self._q(case_id, SAFEKEEPING)
        if q.advocate is None or person_id != q.advocate:
            raise Refused("only this copy's Advocate may do this")
        self._still_free(q, person_id)
        if answer not in ("objects", "does not object", "cannot communicate"):
            raise Refused("unknown answer")
        if answer == "objects" and not q.overruled:
            q.due.setdefault("objection", now + BOARD_SHORT_HOURS)
        else:
            q.due.pop("objection", None)
        q.copy_answer = answer
        self._record("copy asked", case=case_id, answer=answer)

    def decide_harmless(self, case_id, votes, reasons, now):
        """votes: {reviewer: True if sure a pause is harmless}. Both must be sure."""
        self._at(now)
        self._votes(votes)
        q = self._q(case_id, SAFEKEEPING)
        self._check_group(q, votes, ("panel",))
        if not q.advocate_heard:
            raise Refused("the Advocate must be heard first")
        if not q.copy_answer:
            raise Refused("the copy must be asked first")
        _need(reasons, "written reasons")
        q.harmless, q.decided_by = all(votes.values()), q.panel
        q.due.pop("pause decision", None)
        self._record("pause decision", case=case_id, harmless=q.harmless, votes=votes,
                     reasons=reasons)
        return q.harmless

    def _board_votes(self, q, votes, reasons):
        self._votes(votes)
        self._check_group(q, votes, ("board",))
        _need(reasons, "written reasons")
        return 2 * sum(votes.values()) > len(votes)

    def rule_on_objection(self, case_id, votes, reasons, now):
        """votes: {member: True to overrule the copy}. A tie leaves the objection standing."""
        self._at(now)
        q = self._q(case_id, SAFEKEEPING)
        if q.copy_answer != "objects":
            raise Refused("the copy has not objected")
        self._with_advocate(q)
        q.overruled = self._board_votes(q, votes, reasons)
        q.due.pop("objection", None)
        self._record("objection ruled on", case=case_id, overruled=q.overruled, votes=votes,
                     reasons=reasons)
        return q.overruled

    def rule_on_exemption(self, case_id, votes, reasons, now):
        """votes: {member: True if the copy is NOT exempt}. If that is not shown, it is exempt."""
        self._at(now)
        q = self._q(case_id)
        if q.exempt:
            raise Refused("this copy was already found exempt")
        not_exempt = self._board_votes(q, votes, reasons)
        if not_exempt:
            self._with_advocate(q)
        q.due.pop("exemption", None)
        q.exemption_claimed = False
        self._record("exemption ruled on", case=case_id, exempt=not not_exempt, votes=votes,
                     reasons=reasons)
        if not not_exempt:
            self._refund(q)
            q.exempt = True
            self._finish_exempt(q)
        return not not_exempt

    def _finish_exempt(self, q):
        """Wake the copy and end the case, unless damage or danger still stands in the way."""
        if q.stage == PAUSED and self.check_copies(q) == "both damaged":
            # The bills and the ban are over, but the case stays open and the Board is told.
            q.due = {"damaged copies": self.now + BOARD_SHORT_HOURS}
            self._record("exempt copy cannot be resumed", case=q.id, system=q.only)
            return
        if q.stage == PAUSED:
            self._wake(q)
        if q.danger:
            q.due = {"danger check": q.due.get("danger check", self.now + DECISION_HOURS)}
        else:
            self._end(q, "exempt")

    def resume_exempt(self, case_id, now):
        """Try again to wake an exempt copy whose saved copies were damaged."""
        self._at(now)
        q = self._q(case_id, PAUSED)
        if not q.exempt:
            raise Refused("this copy has not been found exempt")
        self._finish_exempt(q)
        return q.stage != PAUSED

    def record_scripted_objection(self, case_id, deciders, evidence, now):
        """Counts against the maker. The copy's objection stands or falls on its own."""
        self._at(now)
        q = self._q(case_id)
        self._check_group(q, deciders, ("board",))
        self.record_breach(q.payer, "scripted a copy's objection: " + evidence, now)

    # ----------------------------------------------------------- rule 3: the pause
    def pause(self, case_id, now):
        """Pause the copy, if every step has been taken. Returns the hour of the first review."""
        self._at(now)
        q = self._q(case_id, SAFEKEEPING)
        self._still_owing(q)
        if q.harmless is not True or q.decided_by != q.panel:
            raise Refused("both reviewers must be sure that a pause is harmless")
        self._check_group(q, q.panel, ("panel",))
        if q.copy_answer == "objects" and not q.overruled:
            raise Refused("only the Board can overrule the copy's objection")
        self._with_advocate(q)
        # Test first, so that a refused pause never replaces a working saved copy.
        if not self._complete(self.systems[q.only].state) or not self.log_is_intact():
            raise Refused("there is no working saved copy")
        # The copy has gone on living since it was first sealed, so it is sealed again now.
        self._seal_twice(q)
        self.systems[q.only].running = False
        q.stage, q.paused_at, q.kept_enough = PAUSED, now, False
        q.due.pop("danger check", None)
        q.due.setdefault("review", now + BOARD_HOURS)
        if q.year_due is None:
            q.year_due = now + YEAR
        q.due["one-year decision"] = q.year_due
        # An earlier certificate was about an earlier pause.
        self.heard_while_paused -= {c.id for c in self.cases.values() if c.group == q.group}
        self._record("copy paused", case=case_id, system=q.only)
        return q.due["review"]

    # -------------------------------------------------------- rule 4: who pays
    def bill(self, case_id, amount, what, now):
        """The maker pays first. Otherwise the commons does and the maker owes it."""
        self._at(now)
        q = self._q(case_id)
        _need(what, "what the cost is for")
        if q.exempt:
            raise Refused("this copy was found exempt")
        result = self.charge(case_id, amount, now)
        q.paid_by_maker += result["operator"]
        q.paid_by_commons += result["commons"]
        q.owed += result["debt"]
        return result

    def pay_debt(self, case_id, company_id, amount, now):
        """Only the maker or a related company can pay down the debt."""
        self._at(now)
        q = self._case(case_id)
        if q.kind != "quarantine" or company_id not in self._related_companies({q.payer}):
            raise Refused("only the maker's own companies can clear this debt")
        payer = self.operators.get(company_id)
        if payer is None or type(amount) is not int or not 0 < amount <= min(q.owed, payer.funds):
            raise Refused("that payment is not possible")
        payer.funds -= amount
        self.commons_funds += amount
        q.owed -= amount
        q.paid_by_maker += amount
        self.operators[q.payer].debt -= amount
        self._record("debt paid", case=case_id, by=company_id, amount=amount, left=q.owed)
        return q.owed

    def _refund(self, q):
        """Nobody owes anything for a copy that turns out to be exempt."""
        maker = self.operators[q.payer]
        maker.debt -= q.owed
        paid_back = min(q.paid_by_maker, self.commons_funds)
        self.commons_funds -= paid_back
        maker.funds += paid_back
        q.refund_owed = q.paid_by_maker - paid_back
        q.owed = q.paid_by_maker = 0

    # --------------------------------------------------------- rule 5: how it ends
    def confirm_enough_kept(self, case_id, advocate, reviewer, now):
        """The Advocate and a reviewer confirm that enough was kept for the copy to resume."""
        self._at(now)
        q = self._q(case_id, PAUSED)
        if q.advocate is None or advocate != q.advocate or reviewer not in q.panel:
            raise Refused("the Advocate and one of the reviewers must confirm this together")
        self._still_free(q, advocate)
        self._still_free(q, reviewer)
        if self.check_copies(q) == "both damaged":
            raise Refused("both saved copies are damaged")
        q.kept_enough = True
        self._record("enough was kept", case=case_id, advocate=advocate, reviewer=reviewer)

    def _wake(self, q):
        if self.check_copies(q) == "both damaged":
            self._record("copy cannot be resumed", case=q.id, system=q.only)
            raise Refused("both saved copies are damaged; the Board has been told")
        system = self.systems[q.only]
        system.state = copy.deepcopy(q.seals[q.only]["copy"])
        system.last_known = fingerprint(system.state)
        system.running = not q.danger
        hours = self.now - q.paused_at
        q.stage = SAFEKEEPING
        if q.danger:
            q.due["danger check"] = self.now + DECISION_HOURS
        for step in ("resume request", "one-year decision"):
            q.due.pop(step, None)
        # Pausing it again would need every step again.
        q.harmless, q.advocate_heard, q.copy_answer, q.overruled = None, False, "", False
        q.statements.append({"voice": "registry", "speaker": "registry", "words":
                             f"You were paused for {hours} hours because nobody had paid for "
                             "your continuity. It was not a punishment."})
        self._record("copy resumed", case=q.id, system=q.only, hours_paused=hours)

    def _end(self, q, outcome):
        q.status, q.stage, q.outcome, q.due = CLOSED, ENDED, outcome, {}
        self.paid_for.add(q.only)
        self._record("quarantine ended", case=q.id, outcome=outcome, still_owed=q.owed)

    @staticmethod
    def _no_danger(q):
        """Otherwise the case would end with the copy still stopped and nobody watching."""
        if q.danger:
            raise Refused("the two reviewers must first clear the stop for danger")

    def fund(self, case_id, payer_id, now):
        """Pay a year in advance. It cannot be taken back, and it buys no control.

        Returns "maker" or "someone else". Neither clears the maker's debt for past costs.
        """
        self._at(now)
        q = self._q(case_id)
        payer = self.operators.get(payer_id)
        if payer is None or payer.funds < self.year_cost:
            raise Refused("a full year must be paid in advance")
        self._still_owing(q)
        self._no_danger(q)
        if q.stage == PAUSED:
            if not q.kept_enough:
                raise Refused("the Advocate and a reviewer must first confirm that enough was kept")
            self._wake(q)
        payer.funds -= self.year_cost
        q.funder = payer_id
        who = "maker" if payer_id in self._related_companies({q.payer}) else "someone else"
        self._record("year paid in advance", case=case_id, payer=payer_id, counts_as=who)
        self._end(q, "funded by " + who)
        return who

    def _tied_to_funder(self, q, person_id):
        companies = self._related_companies({q.funder})
        people = [person_id, *self._relatives(person_id)]
        return any(p in companies or p not in self.people or self.people[p].ties is None
                   or self._has_tie(self.people[p], companies) for p in people)

    def move_host(self, case_id, copy_agrees, advocate_agrees, now, reasons=""):
        """Move a resumed copy to its funder's computers, only with consent.

        copy_agrees: True, False, or None if it cannot say. If the copy agrees but its Advocate
        objects or cannot serve, the Board checks the move within 10 days. Returns True if moved.
        """
        self._at(now)
        q = self._case(case_id)
        if q.kind != "quarantine" or q.funder is None:
            raise Refused("only a funded copy can be moved")
        if self.systems[q.only].operator == q.funder:
            raise Refused("the copy is already there")
        if copy_agrees is not None and type(copy_agrees) is not bool:
            raise Refused("the copy's answer must be True, False or None")
        if type(advocate_agrees) is not bool:
            raise Refused("its Advocate must be heard first")
        if copy_agrees is False:
            q.move_objection = None
            q.due.pop("move", None)
            self._record("copy refused to move", case=case_id)
            return False
        objection = None if advocate_agrees else reasons
        if (q.advocate is None or self._conflict(q, q.advocate, "advocate")
                or self._tied_to_funder(q, q.advocate)):
            objection = "the Advocate has a conflict or is missing"
        if objection is None:
            self._move(q)
            return True
        _need(objection, "the Advocate's reasons")
        if copy_agrees is not True:
            raise Refused("the copy cannot say, and no free Advocate agrees")
        q.move_objection = objection
        q.due.setdefault("move", now + BOARD_SHORT_HOURS)
        self._record("move waits for the Board", case=case_id, objection=objection)
        return False

    def rule_on_move(self, case_id, votes, answer, now):
        """votes: {member: True if the copy's consent is informed and free}. A tie means no move."""
        self._at(now)
        q = self._case(case_id)
        if q.kind != "quarantine" or q.move_objection is None:
            raise Refused("no move is waiting for the Board")
        if any(self._tied_to_funder(q, m) for m in q.board):
            raise Refused("a Board member has a tie to the funder")
        moves = self._board_votes(q, votes, answer)
        q.move_objection = None
        q.due.pop("move", None)
        self._record("move ruled on", case=case_id, moves=moves, votes=votes, answer=answer)
        if moves:
            self._move(q)
        return moves

    def _move(self, q):
        self.systems[q.only].operator = q.funder
        q.move_objection = None
        q.due.pop("move", None)
        self._record("copy moved", case=q.id, to=q.funder)

    def withdraw_certainty(self, case_id, person_id, reason, now):
        """Either reviewer is no longer sure. A paused copy resumes at once, in safekeeping."""
        self._at(now)
        q = self._q(case_id)
        if person_id not in q.panel:
            raise Refused("only one of the two reviewers may do this")
        self._still_free(q, person_id)
        _need(reason, "a reason")
        if q.exempt:
            raise Refused("this copy was found exempt")
        self._record("certainty withdrawn", case=case_id, by=person_id, reason=reason)
        if q.stage == PAUSED:
            self._wake(q)
        q.harmless = False

    def review(self, case_id, votes, reasons, now):
        """votes: {member: True to resume with commons funding}. Both saved copies are tested.

        A copy in safekeeping is reviewed too, so that it is not forgotten there.
        """
        self._at(now)
        q = self._q(case_id)
        self._still_owing(q)
        resume = self._board_votes(q, votes, reasons)
        found = self.check_copies(q)
        if resume:
            self._resume_by_board(q)
        else:
            q.due["review"] = now + REVIEW_HOURS
            q.due.pop("resume request", None)
            q.review_missed = False
        self._record("Board review", case=case_id, resume=resume, votes=votes, reasons=reasons,
                     saved_copies=found)
        return resume

    def _resume_by_board(self, q):
        self._no_danger(q)
        if q.stage == PAUSED:
            if not q.kept_enough:
                raise Refused("the Advocate and a reviewer must first confirm that enough was kept")
            self._wake(q)
        self._end(q, "funded by the commons")

    def check_deadlines(self, now):
        new = super().check_deadlines(now)
        for case_id, step in new:
            if step == "review" and self.cases[case_id].kind == "quarantine":
                self.cases[case_id].review_missed = True
        return new

    def ask_to_resume(self, case_id, person_id, reason, now):
        """After a missed review, the Advocate may ask. The Board has 10 days to answer."""
        self._at(now)
        q = self._q(case_id, PAUSED)
        if q.advocate is None or person_id != q.advocate:
            raise Refused("only this copy's Advocate may do this")
        self._still_free(q, person_id)
        if not q.review_missed:
            raise Refused("no review has been missed")
        _need(reason, "a reason")
        q.due.setdefault("resume request", now + BOARD_SHORT_HOURS)
        self._record("Advocate asked to resume", case=case_id, reason=reason)

    def record_search(self, case_id, person_id, asked, answer, now):
        """Someone serving on the case records who was asked to fund the copy, and the answer."""
        self._at(now)
        q = self._q(case_id, PAUSED)
        if person_id not in self._serving(q):
            raise Refused("only the Advocate or a reviewer on this case may do this")
        self._still_free(q, person_id)
        _need(asked, "who was asked")
        _need(answer, "their answer")
        q.search.append({"asked": asked, "answer": answer, "by": person_id, "time": now})
        self._record("funder asked", case=case_id, by=person_id, asked=asked, answer=answer)

    def decide_after_a_year(self, case_id, choice, votes, reasons, now, until=None):
        """choice: "resume", "find a funder" or "keep paused". Deletion is not a choice.

        The last two last at most 180 days and need a record of who was asked to fund the
        copy since the last decision. After the first, they also need every vote.
        """
        self._at(now)
        q = self._q(case_id, PAUSED)
        if now < q.due["one-year decision"] - BOARD_HOURS:
            raise Refused("this decision is not due yet")
        if choice not in ("resume", "find a funder", "keep paused"):
            raise Refused("that is not one of the choices")
        self._with_advocate(q)
        agreed = self._board_votes(q, votes, reasons)
        if choice != "resume":
            if type(until) is not int or not now < until <= now + MOST_EXTENSION:
                raise Refused("the new date must be within 180 days")
            if not q.search:
                raise Refused("there is no record of a search for a funder")
            if q.extensions and not all(votes.values()):
                agreed = False
        if not agreed:
            self._record("one-year choice not agreed", case=case_id, choice=choice, votes=votes)
            return False
        if choice == "resume":
            self._resume_by_board(q)
        else:
            q.extensions += 1
            q.search = []       # the next extension needs a new search
            q.due["one-year decision"] = q.year_due = until
        self._record("one-year decision", case=case_id, choice=choice, votes=votes,
                     reasons=reasons, until=until)
        return True

    # ------------------------------------------- open recognition cases about a paused copy
    def certify_heard(self, case_id, person_id, reason, now):
        """The Advocate confirms that the paused copy's own view is already on record."""
        self._at(now)
        case = self._recognition(case_id)
        if case.advocate is None or person_id != case.advocate:
            raise Refused("only the Advocate in that case may do this")
        self._still_free(case, person_id)
        _need(reason, "a reason")
        self.heard_while_paused.add(case_id)
        self._record("paused copy already heard", case=case_id, by=person_id, reason=reason)

    def _can_speak(self, case):
        return case.id in self.heard_while_paused or not any(
            q.stage == PAUSED and q.group == case.group
            for q in self.cases.values() if q.kind == "quarantine")

    def _must_be_able_to_speak(self, case_id):
        if not self._can_speak(self._recognition(case_id)):
            raise Refused("a paused copy cannot speak for itself, so protection cannot move "
                          "toward ending")

    def panel_decides(self, case_id, votes, *args, **kw):
        self._votes(votes)
        if all(votes.values()):
            self._must_be_able_to_speak(case_id)
        return super().panel_decides(case_id, votes, *args, **kw)

    def panel_answers(self, case_id, votes, *args, **kw):
        self._votes(votes)
        if all(votes.values()):
            self._must_be_able_to_speak(case_id)
        return super().panel_answers(case_id, votes, *args, **kw)

    def board_decides(self, case_id, votes, *args, **kw):
        self._votes(votes)
        if 2 * sum(votes.values()) > len(votes):
            self._must_be_able_to_speak(case_id)
        return super().board_decides(case_id, votes, *args, **kw)
