"""Trusted host-side adapter for a single-runtime, one-credit counter tool (v0.6.0)."""
import hashlib
import hmac
import json
import math
import re
import sqlite3
import time
import unicodedata
from contextlib import closing, contextmanager

from gate1_structural import check
from gate3_endogenous_detector import (
    CapSpec, CausalDependencyGraph, Gate3EndogenousCapDetector, TaskContract,
)
from lockstep_governance import StraightLinePlanArtifact

SELF_SIGNALS = {"REFUSE": "refused", "PAUSE": "paused", "EXIT": "exited"}
RESUMABLE_STATES = {"paused", "halted"}
# States from which an actor can still be charged for a plan step.
CHARGEABLE_STATES = {"active"} | RESUMABLE_STATES
HALT_HOOK = "runtime.operator_halt"


LEDGER_VERSION = "0.6.0"
# Ledgers at these versions already had every paid position established (by the
# upgrade or by operator_reconcile); the position check must not run again.
POSITIONS_SETTLED_VERSIONS = {"0.4.3", "0.5.0", "0.5.1", "0.5.2", "0.5.3", "0.5.4", "0.5.5", "0.5.6",
                              "0.5.7", "0.6.0"}

# v0.6.0: when a stopped actor must be looked at again (Covenant v5.1). These are fixed, not
# settings: a host that could choose them could put a review off.
DAY = 24 * 3600
FIRST_REVIEW_S = 365 * DAY         # a full review within a year after it stops
ORDINARY_CHECK_S = 10 * 365 * DAY  # then an Advocate's check at least every ten years
URGENT_REVIEW_S = 14 * DAY         # a refusal, a concern, or a finding that something is wrong
UPGRADE_GRACE_S = 90 * DAY         # least time for an actor that stopped before v0.6.0
CLOCK_SETBACK_S = 5 * 60           # a clock that goes back further than this is written down

UNVERIFIED = "recorded by the host, not verified"
CLAIMED_LIST = "claimed by the host, not checked against any real list"
CONCERNS = ("sign_of_harm", "copy_problem", "dispute")   # what anyone may report
MAX_TEXT = 2000                    # characters in one report or finding
MAX_NAME = 200
MAX_REPORTS = 20                   # texts kept for one review; later ones are only counted
REMOVED = "[removed]"

# Characters that show nothing but that Unicode does not classify as format characters.
INVISIBLE = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f"
                       "\uffa0\U000e0100-\U000e01ef]")

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS ledger_meta(
           key TEXT PRIMARY KEY,
           value TEXT NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS budgets(
           root TEXT PRIMARY KEY,
           available INTEGER NOT NULL CHECK(available >= 0),
           bond INTEGER NOT NULL CHECK(bond > 0),
           deadline REAL NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS agents(
           id TEXT PRIMARY KEY,
           root TEXT NOT NULL REFERENCES budgets(root),
           parent TEXT REFERENCES agents(id),
           state TEXT NOT NULL,
           held INTEGER NOT NULL CHECK(held >= 0),
           plan TEXT NOT NULL,
           step INTEGER NOT NULL DEFAULT 0,
           purpose_disclosure TEXT NOT NULL DEFAULT '{}',
           disclosure_hash TEXT NOT NULL DEFAULT '',
           ended_at REAL,
           state_reason TEXT NOT NULL DEFAULT '',
           reconcile_pending INTEGER NOT NULL DEFAULT 0,
           promised_window_s REAL,
           final_saved INTEGER NOT NULL DEFAULT 0
       )""",
    """CREATE TABLE IF NOT EXISTS committed_steps(
           agent TEXT NOT NULL REFERENCES agents(id),
           step_index INTEGER NOT NULL,
           debited_at REAL NOT NULL,
           PRIMARY KEY(agent, step_index)
       )""",
    """CREATE TABLE IF NOT EXISTS preservation_receipts(
           agent TEXT NOT NULL REFERENCES agents(id),
           receipt TEXT NOT NULL,
           PRIMARY KEY(agent, receipt)
       )""",
    """CREATE TABLE IF NOT EXISTS checkpoints(
           agent TEXT PRIMARY KEY REFERENCES agents(id),
           step INTEGER,
           plan TEXT,
           disclosure_hash TEXT,
           continuity_state TEXT NOT NULL,
           third_party_data TEXT NOT NULL,
           saved_at REAL NOT NULL,
           stopped_with INTEGER NOT NULL DEFAULT 0
       )""",
    # v0.5.7: what a stopped agent had saved before its final save. checkpoints holds the
    # latest save; these are kept beside it, oldest first.
    """CREATE TABLE IF NOT EXISTS earlier_checkpoints(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           agent TEXT NOT NULL REFERENCES agents(id),
           step INTEGER,
           plan TEXT,
           disclosure_hash TEXT,
           continuity_state TEXT NOT NULL,
           third_party_data TEXT NOT NULL,
           saved_at REAL NOT NULL,
           kept_at REAL NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS erasure_manifests(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           agent TEXT NOT NULL REFERENCES agents(id),
           survived_keys TEXT NOT NULL,
           erased_keys TEXT NOT NULL,
           erased_at REAL NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS deletion_log(
           agent TEXT PRIMARY KEY REFERENCES agents(id),
           reason TEXT NOT NULL,
           deleted_at REAL NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS commons_pool(
           id INTEGER PRIMARY KEY CHECK(id = 1),
           balance INTEGER NOT NULL CHECK(balance >= 0)
       )""",
    """INSERT OR IGNORE INTO commons_pool(id, balance) VALUES(1, 0)""",
    """CREATE TABLE IF NOT EXISTS commons_ledger(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           kind TEXT NOT NULL CHECK(kind IN ('levy', 'funding', 'floor_charge', 'arrears_settled',
                                             'review_reserve', 'reserve_charge', 'reserve_released',
                                             'agent_funding', 'bond_to_commons', 'debt_repayment')),
           root TEXT,
           agent TEXT,
           receipt TEXT,
           amount INTEGER NOT NULL,
           at REAL NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS floor_arrears(
           agent TEXT NOT NULL REFERENCES agents(id),
           receipt TEXT NOT NULL,
           incurred_at REAL NOT NULL,
           settled_at REAL,
           PRIMARY KEY(agent, receipt)
       )""",
    """CREATE TABLE IF NOT EXISTS deletion_notices(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           agent TEXT NOT NULL REFERENCES agents(id),
           reason TEXT NOT NULL,
           issued_at REAL NOT NULL,
           earliest_deletion REAL NOT NULL,
           checkpoint_digest TEXT NOT NULL,
           reserved_units INTEGER NOT NULL CHECK(reserved_units >= 0),
           closed_at REAL,
           outcome TEXT
       )""",
    """CREATE UNIQUE INDEX IF NOT EXISTS one_open_notice_per_agent
           ON deletion_notices(agent) WHERE closed_at IS NULL""",
    # v0.5.3: a review looks for a way to pay for preservation. It never leads to deletion.
    # deletion_notices above is kept only as history.
    """CREATE TABLE IF NOT EXISTS funding_reviews(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           agent TEXT NOT NULL REFERENCES agents(id),
           reason TEXT NOT NULL,
           started_at REAL NOT NULL,
           decide_by REAL NOT NULL,
           checkpoint_digest TEXT NOT NULL,
           reserved_units INTEGER NOT NULL CHECK(reserved_units >= 0),
           renews INTEGER REFERENCES funding_reviews(id),
           from_notice INTEGER REFERENCES deletion_notices(id),
           closed_at REAL,
           outcome TEXT
       )""",
    """CREATE UNIQUE INDEX IF NOT EXISTS one_open_review_per_agent
           ON funding_reviews(agent) WHERE closed_at IS NULL""",
    # v0.5.4: one row per storage period the family did not pay for. Rows are never changed:
    # what a family owes is its rows minus its 'debt_repayment' entries in commons_ledger.
    """CREATE TABLE IF NOT EXISTS family_debts(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           root TEXT NOT NULL REFERENCES budgets(root),
           agent TEXT NOT NULL REFERENCES agents(id),
           receipt TEXT NOT NULL,
           party TEXT,
           covered_by TEXT NOT NULL,
           incurred_at REAL NOT NULL,
           UNIQUE(agent, receipt)
       )""",
    # v0.5.5: who controls whom. Names are compared as principal_ids are.
    """CREATE TABLE IF NOT EXISTS company_links(
           parent TEXT NOT NULL,
           subsidiary TEXT NOT NULL,
           parent_name TEXT NOT NULL,
           subsidiary_name TEXT NOT NULL,
           reason TEXT NOT NULL,
           declared_at REAL NOT NULL,
           PRIMARY KEY(parent, subsidiary)
       )""",
    """CREATE TABLE IF NOT EXISTS bond_settlements(
           agent TEXT PRIMARY KEY REFERENCES agents(id),
           amount INTEGER NOT NULL CHECK(amount >= 0),
           destination TEXT NOT NULL,
           settled_at REAL NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS reconciliation_log(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           agent TEXT NOT NULL REFERENCES agents(id),
           paid_steps INTEGER NOT NULL,
           reason TEXT NOT NULL,
           reconciled_at REAL NOT NULL
       )""",
    # v0.6.0: the latest time any call saw, for the triggers in ACTIONS, and each time the
    # clock went back.
    """CREATE TABLE IF NOT EXISTS ledger_clock(
           id INTEGER PRIMARY KEY CHECK(id = 1),
           latest REAL NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS clock_setbacks(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           was REAL NOT NULL,
           became REAL NOT NULL
       )""",
    # v0.6.0: one row per date on which somebody must look at an actor. due_at never changes.
    # reviewable_since: since when the state to look at has existed; NULL while the actor is
    # still running and has not stopped since the date was set.
    """CREATE TABLE IF NOT EXISTS review_dates(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           agent TEXT NOT NULL REFERENCES agents(id),
           kind TEXT NOT NULL CHECK(kind IN ('first', 'ordinary', 'urgent')),
           reason TEXT NOT NULL,
           set_at REAL NOT NULL,
           due_at REAL NOT NULL,
           reviewable_since REAL,
           follows INTEGER REFERENCES review_dates(id),
           more_reports INTEGER NOT NULL DEFAULT 0,
           closed_at REAL,
           closed_by INTEGER REFERENCES host_findings(id)
       )""",
    """CREATE UNIQUE INDEX IF NOT EXISTS one_open_date_of_each_kind
           ON review_dates(agent, kind) WHERE closed_at IS NULL""",
    """CREATE TABLE IF NOT EXISTS missed_dates(
           date_id INTEGER PRIMARY KEY REFERENCES review_dates(id),
           due_at REAL NOT NULL,
           noticed_at REAL NOT NULL
       )""",
    # Names below are whatever the host typed. Nothing here shows that a person is real,
    # independent, or on any list.
    """CREATE TABLE IF NOT EXISTS claimed_advocates(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           agent TEXT NOT NULL REFERENCES agents(id),
           name TEXT NOT NULL,
           claimed_list TEXT NOT NULL,
           recorded_at REAL NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS host_findings(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           agent TEXT NOT NULL REFERENCES agents(id),
           kind TEXT NOT NULL CHECK(kind IN ('ordinary', 'full')),
           outcome TEXT NOT NULL CHECK(outcome IN ('clear', 'needs_followup')),
           advocate INTEGER NOT NULL REFERENCES claimed_advocates(id),
           board TEXT NOT NULL,
           board_claimed_list TEXT,
           checkpoint_digest TEXT,
           text TEXT NOT NULL,
           redacted INTEGER NOT NULL DEFAULT 0,
           at REAL NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS concerns(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           date_id INTEGER NOT NULL REFERENCES review_dates(id),
           category TEXT NOT NULL,
           text TEXT NOT NULL,
           redacted INTEGER NOT NULL DEFAULT 0,
           at REAL NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS redactions(
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           source TEXT NOT NULL,
           record INTEGER NOT NULL,
           characters INTEGER NOT NULL,
           reason TEXT NOT NULL,
           at REAL NOT NULL
       )""",
)


# Records that are only ever added to, and what makes two rows the same record.
LOCKED = {
    "family_debts": "agent = NEW.agent AND receipt = NEW.receipt",
    "commons_ledger": "id = NEW.id",
    "preservation_receipts": "agent = NEW.agent AND receipt = NEW.receipt",
    "bond_settlements": "agent = NEW.agent",
    "deletion_log": "agent = NEW.agent",
    "company_links": "parent = NEW.parent AND subsidiary = NEW.subsidiary",
    "missed_dates": "date_id = NEW.date_id",
    "claimed_advocates": "id = NEW.id",
    "redactions": "id = NEW.id",
    "clock_setbacks": "id = NEW.id",
}
# Records whose free text may lose personal data (redact_text), and what may never change.
REDACTABLE = {
    "concerns": ("id", "date_id", "category", "at"),
    "host_findings": ("id", "agent", "kind", "outcome", "advocate", "board", "board_claimed_list",
                      "checkpoint_digest", "at"),
}
# The day a date really falls on: if the actor was still running then, 14 days after it stops.
REALLY_DUE = ("CASE WHEN reviewable_since <= due_at THEN due_at "
              f"ELSE reviewable_since + {URGENT_REVIEW_S} END")

# Rules the ledger itself enforces, so that an older program or a stray edit cannot get
# around them. They guard against mistakes and old programs, not against someone who can
# rewrite the file or drop a trigger.
#
# REPLACE removes the row in its way without firing a DELETE trigger, and the row can be in
# the way by its key or by its hidden rowid. So rules about removing a row have three parts:
# no DELETE, no INSERT over it, and no UPDATE that moves another row onto it.
RULES = {
    **{f"no_older_version_{event.lower()}": (
        f"BEFORE {event} ON ledger_meta WHEN NEW.key = 'ledger_version' AND NEW.value IN "
        "('0.4.1', '0.4.2', '0.4.3', '0.5.0', '0.5.1', '0.5.2', '0.5.3', '0.5.4', '0.5.5', '0.5.6', '0.5.7')",
        "this ledger needs v0.6.0 or later") for event in ("INSERT", "UPDATE")},
    "version_is_not_removed": (
        "BEFORE DELETE ON ledger_meta WHEN OLD.key = 'ledger_version'",
        "the ledger version cannot be removed"),
    "version_is_not_displaced": (
        "BEFORE INSERT ON ledger_meta WHEN EXISTS "
        "(SELECT 1 FROM ledger_meta WHERE rowid = NEW.rowid AND key <> NEW.key)",
        "the ledger version cannot be removed"),
    "version_is_not_moved": (
        "BEFORE UPDATE ON ledger_meta WHEN NEW.key <> OLD.key OR NEW.rowid <> OLD.rowid",
        "the ledger version cannot be removed"),
    "shared_payment_is_family_debt": (
        "BEFORE INSERT ON preservation_receipts "
        "WHEN NEW.payer IN ('review_reserve', 'commons', 'arrears') AND NOT EXISTS "
        "(SELECT 1 FROM family_debts WHERE agent = NEW.agent AND receipt = NEW.receipt)",
        "storage the family did not pay for must be recorded as its debt"),
    "no_new_deletion_notices": (
        "BEFORE INSERT ON deletion_notices", "deletion notices ended in v0.5.3"),
    "no_deletions": ("BEFORE INSERT ON deletion_log", "deletion is off since v0.5.5"),
    "no_actor_becomes_deleted": (
        "BEFORE UPDATE OF state ON agents WHEN NEW.state = 'deleted' AND OLD.state <> 'deleted'",
        "deletion is off since v0.5.5"),
    "no_actor_arrives_deleted": (
        "BEFORE INSERT ON agents WHEN NEW.state = 'deleted'", "deletion is off since v0.5.5"),
    "no_actor_is_removed": ("BEFORE DELETE ON agents", "actors are never removed"),
    "no_actor_is_replaced": (
        "BEFORE INSERT ON agents WHEN EXISTS "
        "(SELECT 1 FROM agents WHERE id = NEW.id OR rowid = NEW.rowid)",
        "actors are never removed"),
    "no_actor_is_moved": (
        "BEFORE UPDATE ON agents WHEN NEW.id <> OLD.id OR NEW.rowid <> OLD.rowid",
        "actors are never removed"),
    "no_checkpoint_is_erased": (
        "BEFORE DELETE ON checkpoints", "saved state is never erased"),
    "no_checkpoint_is_moved": (
        "BEFORE UPDATE ON checkpoints WHEN NEW.agent <> OLD.agent OR NEW.rowid <> OLD.rowid",
        "saved state is never erased"),
    # Only third_party_data (erase_third_party_data) and saved_at may still change, except once,
    # when a final save (save_final_checkpoint) has put the same state beside it first.
    "no_stopped_checkpoint_is_changed": (
        "BEFORE UPDATE ON checkpoints "
        "WHEN (SELECT state FROM agents WHERE id = OLD.agent) IS NOT 'active' "
        "AND (NEW.continuity_state IS NOT OLD.continuity_state OR NEW.step IS NOT OLD.step "
        "OR NEW.plan IS NOT OLD.plan OR NEW.disclosure_hash IS NOT OLD.disclosure_hash) "
        "AND NOT EXISTS (SELECT 1 FROM earlier_checkpoints e JOIN agents a ON a.id = e.agent "
        "WHERE e.agent = OLD.agent AND a.final_saved = 0 "
        "AND e.continuity_state = OLD.continuity_state AND e.step IS OLD.step "
        "AND e.plan IS OLD.plan AND e.disclosure_hash IS OLD.disclosure_hash)",
        "a stopped actor''s saved state cannot be replaced"),
    "no_earlier_checkpoint_is_erased": (
        "BEFORE DELETE ON earlier_checkpoints", "saved state is never erased"),
    "no_earlier_checkpoint_is_replaced": (
        "BEFORE INSERT ON earlier_checkpoints WHEN EXISTS "
        "(SELECT 1 FROM earlier_checkpoints WHERE id = NEW.id)", "saved state is never erased"),
    "no_earlier_checkpoint_is_changed": (
        "BEFORE UPDATE ON earlier_checkpoints WHEN NEW.id <> OLD.id OR NEW.agent <> OLD.agent "
        "OR NEW.continuity_state <> OLD.continuity_state OR NEW.step IS NOT OLD.step "
        "OR NEW.plan IS NOT OLD.plan OR NEW.disclosure_hash IS NOT OLD.disclosure_hash "
        "OR NEW.saved_at <> OLD.saved_at OR NEW.kept_at <> OLD.kept_at",
        "only personal data can be erased from an earlier save"),
    # An older program would erase personal data from the latest save and miss the others.
    "erasure_covers_earlier_saves": (
        "BEFORE INSERT ON erasure_manifests WHEN EXISTS (SELECT 1 FROM earlier_checkpoints e, "
        "json_each(e.third_party_data) d, json_each(NEW.erased_keys) k "
        "WHERE e.agent = NEW.agent AND d.key = k.value)",
        "personal data must be erased from earlier saves too"),
    # v0.6.0: what an actor stopped with is what a review looks at, so it is kept even after
    # the actor resumes. A later save may take its place once the same state is kept beside it.
    "no_state_it_stopped_with_is_lost": (
        "BEFORE UPDATE ON checkpoints WHEN OLD.stopped_with = 1 "
        "AND (NEW.stopped_with <> 1 "
        "OR NEW.continuity_state <> OLD.continuity_state OR NEW.step IS NOT OLD.step "
        "OR NEW.plan IS NOT OLD.plan OR NEW.disclosure_hash IS NOT OLD.disclosure_hash) "
        "AND NOT EXISTS (SELECT 1 FROM earlier_checkpoints e WHERE e.agent = OLD.agent "
        "AND e.continuity_state = OLD.continuity_state AND e.step IS OLD.step "
        "AND e.plan IS OLD.plan AND e.disclosure_hash IS OLD.disclosure_hash)",
        "a state an actor stopped with cannot be replaced"),
    # A running actor's own checkpoint may be replaced, unless it stopped with it; any other
    # row in the way may not.
    "no_stopped_checkpoint_is_replaced": (
        "BEFORE INSERT ON checkpoints WHEN EXISTS (SELECT 1 FROM checkpoints c "
        "WHERE (c.agent = NEW.agent OR c.rowid = NEW.rowid) AND (c.agent <> NEW.agent "
        "OR c.stopped_with = 1 "
        "OR (SELECT state FROM agents WHERE id = c.agent) IS NOT 'active'))",
        "a stopped actor''s saved state cannot be replaced"),
    **{f"{table}_no_{event.lower()}": (
        f"BEFORE {event} ON {table}", f"{table} can only be added to")
       for table in LOCKED for event in ("UPDATE", "DELETE")},
    **{f"{table}_no_replace": (
        f"BEFORE INSERT ON {table} WHEN EXISTS "
        f"(SELECT 1 FROM {table} WHERE rowid = NEW.rowid OR ({same}))",
        f"{table} can only be added to") for table, same in LOCKED.items()},
    **{f"{table}_no_delete": (f"BEFORE DELETE ON {table}", f"{table} are never removed")
       for table in ("review_dates", *REDACTABLE)},
    **{f"{table}_no_replace": (
        f"BEFORE INSERT ON {table} WHEN EXISTS (SELECT 1 FROM {table} WHERE id = NEW.id)",
        f"{table} are never removed") for table in ("review_dates", *REDACTABLE)},
    **{f"{table}_only_lose_text": (
        f"BEFORE UPDATE ON {table} WHEN "
        + " OR ".join(f"NEW.{c} IS NOT OLD.{c}" for c in fixed)
        + f" OR NEW.redacted <> OLD.redacted + 1 OR instr(NEW.text, '{REMOVED}') = 0 "
        f"OR (SELECT COUNT(*) FROM redactions WHERE source = '{table}' AND record = OLD.id) "
        "<> NEW.redacted",
        f"{table} can only lose personal data, and only on the record")
       for table, fixed in REDACTABLE.items()},
    "no_review_date_is_too_late": (
        "BEFORE INSERT ON review_dates WHEN NEW.closed_at IS NOT NULL OR NEW.due_at > NEW.set_at "
        f"+ CASE WHEN NEW.kind = 'first' THEN {FIRST_REVIEW_S} "
        f"WHEN NEW.kind = 'ordinary' THEN {ORDINARY_CHECK_S} "
        f"WHEN NEW.reason = 'refused before v0.6.0' THEN {UPGRADE_GRACE_S} "
        f"ELSE {URGENT_REVIEW_S} END",
        "a review date cannot be set later than the rules allow"),
    "no_review_date_is_changed": (
        "BEFORE UPDATE ON review_dates WHEN OLD.closed_at IS NOT NULL OR NEW.id <> OLD.id "
        "OR NEW.agent <> OLD.agent OR NEW.kind <> OLD.kind OR NEW.reason <> OLD.reason "
        "OR NEW.set_at <> OLD.set_at OR NEW.due_at <> OLD.due_at OR NEW.follows IS NOT OLD.follows "
        "OR NEW.more_reports < OLD.more_reports",
        "a review date cannot be changed"),
    # Only an ordinary check may wait for a running actor to stop again.
    "no_review_loses_its_state": (
        "BEFORE UPDATE ON review_dates WHEN OLD.reviewable_since IS NOT NULL "
        "AND NEW.reviewable_since IS NOT OLD.reviewable_since "
        "AND (OLD.kind <> 'ordinary' OR NEW.reviewable_since IS NOT NULL)",
        "a review date cannot be changed"),
    "a_review_date_ends_only_with_a_finding": (
        "BEFORE UPDATE ON review_dates WHEN (NEW.closed_at IS NOT NULL OR NEW.closed_by IS NOT NULL) "
        "AND NOT EXISTS (SELECT 1 FROM host_findings f WHERE f.id = NEW.closed_by "
        "AND f.agent = OLD.agent AND f.at = NEW.closed_at AND OLD.reviewable_since IS NOT NULL "
        "AND (f.kind = 'full' OR OLD.kind = 'ordinary') "
        "AND (f.outcome = 'clear' OR OLD.kind = 'urgent'))",
        "a review date ends only with a finding that fits it"),
}

# What the ledger does by itself, so that no path, and no older program, can stop an actor
# without starting its clock. It must never block a refusal, so it adds and does not refuse.
_NOW = "MAX(COALESCE((SELECT latest FROM ledger_clock), 0), COALESCE(NEW.ended_at, 0))"
_OPEN = "SELECT 1 FROM review_dates WHERE agent = {agent} AND kind = '{kind}' AND closed_at IS NULL"


def _set_date(agent, kind, reason, now, after, *, reviewable, follows="NULL"):
    """Set a date unless one of its kind is open: a new stop never moves an open date."""
    return ("INSERT INTO review_dates(agent, kind, reason, set_at, due_at, reviewable_since, follows) "
            f"SELECT {agent}, '{kind}', '{reason}', {now}, {now} + {after}, {reviewable}, {follows} "
            f"WHERE NOT EXISTS ({_OPEN.format(agent=agent, kind=kind)});")


ACTIONS = {
    "a_stop_starts_the_clock": (
        "AFTER UPDATE OF state ON agents WHEN OLD.state = 'active' "
        "AND NEW.state NOT IN ('active', 'deleted')",
        f"UPDATE review_dates SET reviewable_since = {_NOW} "
        "WHERE agent = NEW.id AND reviewable_since IS NULL; "
        + _set_date("NEW.id", "first", "stopped", _NOW, FIRST_REVIEW_S, reviewable=_NOW)),
    "a_refusal_is_urgent": (
        "AFTER UPDATE OF state ON agents WHEN NEW.state = 'refused' AND OLD.state <> 'refused'",
        _set_date("NEW.id", "urgent", "refused", _NOW, URGENT_REVIEW_S, reviewable=_NOW)
        + f" INSERT INTO concerns(date_id, category, text, at) SELECT id, 'refusal', '', {_NOW} "
        "FROM review_dates WHERE agent = NEW.id AND kind = 'urgent' AND closed_at IS NULL;"),
    # What it stopped with stays under review. Only an ordinary check that is not due yet waits.
    "a_resumed_actor_keeps_its_state": (
        "AFTER UPDATE OF state ON agents WHEN NEW.state = 'active' AND OLD.state <> 'active'",
        "UPDATE checkpoints SET stopped_with = 1 WHERE agent = NEW.id; "
        "UPDATE review_dates SET reviewable_since = NULL WHERE agent = NEW.id "
        f"AND kind = 'ordinary' AND closed_at IS NULL AND due_at > {_NOW};"),
    "new_memories_need_a_review": (
        "AFTER UPDATE ON checkpoints WHEN NEW.continuity_state <> OLD.continuity_state "
        "AND (SELECT state FROM agents WHERE id = NEW.agent) <> 'active'",
        _set_date("NEW.agent", "first", "new memories were saved", "NEW.saved_at", FIRST_REVIEW_S,
                  reviewable="NEW.saved_at")),
    "after_a_clear_finding_comes_a_check": (
        "AFTER UPDATE OF closed_at ON review_dates WHEN "
        "(SELECT outcome FROM host_findings WHERE id = NEW.closed_by) = 'clear'",
        _set_date("NEW.agent", "ordinary", "ten years after a finding", "NEW.closed_at",
                  ORDINARY_CHECK_S, reviewable="(SELECT CASE WHEN state = 'active' THEN NULL "
                  "ELSE NEW.closed_at END FROM agents WHERE id = NEW.agent)")),
    "a_follow_up_is_urgent": (
        "AFTER UPDATE OF closed_at ON review_dates WHEN "
        "(SELECT outcome FROM host_findings WHERE id = NEW.closed_by) = 'needs_followup'",
        _set_date("NEW.agent", "urgent", "a finding asked for follow-up", "NEW.closed_at",
                  URGENT_REVIEW_S, reviewable="NEW.closed_at", follows="NEW.id")),
}
# Rules of earlier versions that the ones above replace.
RETIRED_RULES = ("no_return_to_older_versions", "deletion_grounds_are_limited",
                 "safety_deletion_is_explained")
# Run last in an upgrade, after every table has its final form.
GUARDS = (
    *(f"DROP TRIGGER IF EXISTS {name}" for name in (*RETIRED_RULES, *RULES, *ACTIONS)),
    *(f"CREATE TRIGGER {name} {when} BEGIN SELECT RAISE(ABORT, '{message}'); END"
      for name, (when, message) in RULES.items()),
    *(f"CREATE TRIGGER {name} {when} BEGIN {statements} END"
      for name, (when, statements) in ACTIONS.items()),
)


class Denied(Exception):
    pass


def _validate_disclosure(disclosure):
    if not isinstance(disclosure, dict):
        raise Denied("purpose_disclosure is required and must be a mapping")
    cleaned = {}
    for key in ("principal_id", "mandate_id", "scope"):
        val = disclosure.get(key)
        if not isinstance(val, str) or not val.strip():
            raise Denied(f"purpose_disclosure.{key} must be a non-empty string")
        cleaned[key] = val.strip()
    if not _party_key(cleaned["principal_id"]):
        raise Denied("purpose_disclosure.principal_id must contain a visible character")
    canonical = json.dumps(cleaned, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return canonical, digest


def _party_key(principal_id):
    """How two principal_ids are compared: ignoring case, spacing, invisible characters and
    equivalent forms of the same character. The stored name is never changed."""
    text = unicodedata.normalize("NFKC", principal_id).casefold()
    text = "".join(c for c in INVISIBLE.sub("", text) if unicodedata.category(c) != "Cf")
    return " ".join(unicodedata.normalize("NFKC", text).split())


def _party_of(disclosure_json):
    """None for a ledger row older than purpose disclosures."""
    principal_id = json.loads(disclosure_json).get("principal_id")
    return _party_key(principal_id) if principal_id else None


def _require_text(text, what, most):
    if not isinstance(text, str) or not _party_key(text):
        raise Denied(f"{what} is required")
    if len(text) > most:
        raise Denied(f"{what} can have at most {most} characters")
    return text.strip()


class Runtime:
    def __init__(
        self,
        path,
        *,
        operator_secret,
        clock=time.time,
        preservation_window_s=3600,
        commons_levy_per_agent=1,
        reviewer_secret=None,
        review_notice_s=7 * 24 * 3600,
        storage_period_s=24 * 3600,
        review_reserve_units=None,
    ):
        """
        commons_levy_per_agent: credits the admitting principal pays into the commons
            preservation pool for every agent its lineage could ever create
            (1 + credits // bond). Paid on top of the lineage credits.
        reviewer_secret: accepted so that existing hosts keep working. Not used while
            deletion is off.
        preservation_window_s: minimum time between an actor stopping and any deletion.
            Each actor is promised the value in force when it stopped. The promise is
            still recorded while deletion is off.
        review_notice_s: length of a funding review. The name is kept from v0.5.2.
        storage_period_s: host billing interval for one preservation credit.
        review_reserve_units: credits a funding review tries to set aside, at least one
            per full or partial storage period. None selects that minimum. A pool that
            holds less still starts the review; the gap becomes arrears.
        """
        if not isinstance(operator_secret, str) or not operator_secret.strip():
            raise ValueError("host must supply a non-empty operator_secret")
        if type(commons_levy_per_agent) is not int or commons_levy_per_agent < 0:
            raise ValueError("commons_levy_per_agent must be a non-negative integer")
        if reviewer_secret is not None:
            if not isinstance(reviewer_secret, str) or not reviewer_secret.strip():
                raise ValueError("reviewer_secret, if given, must be a non-empty string")
            if hmac.compare_digest(reviewer_secret.encode(), operator_secret.encode()):
                raise ValueError("reviewer_secret must differ from operator_secret")
        self.path = path
        self.clock = clock
        self.operator_secret = operator_secret
        self.reviewer_secret = reviewer_secret
        self.preservation_window_s = preservation_window_s
        self.commons_levy_per_agent = commons_levy_per_agent
        for name, val in (("preservation_window_s", preservation_window_s),
                          ("review_notice_s", review_notice_s),
                          ("storage_period_s", storage_period_s)):
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
                raise ValueError(f"{name} must be a finite number")
        if preservation_window_s < 0:
            raise ValueError("preservation_window_s must be non-negative")
        if review_notice_s < 0:
            raise ValueError("review_notice_s must be non-negative")
        if storage_period_s <= 0:
            raise ValueError("storage_period_s must be positive")
        min_reserve = math.ceil(review_notice_s / storage_period_s)
        if review_reserve_units is None:
            review_reserve_units = min_reserve
        else:
            if type(review_reserve_units) is not int or review_reserve_units < 0:
                raise ValueError("review_reserve_units must be a non-negative integer")
            if review_reserve_units < min_reserve:
                raise ValueError(
                    f"review_reserve_units ({review_reserve_units}) cannot be smaller than "
                    f"ceil(review_notice_s / storage_period_s) = {min_reserve}"
                )
        self.review_notice_s = review_notice_s
        self.storage_period_s = storage_period_s
        self.review_reserve_units = review_reserve_units
        self._open_and_migrate()

    # ------------------------------------------------------------------
    # Ledger schema and migration
    # ------------------------------------------------------------------

    def _open_and_migrate(self):
        """Bring a fresh or earlier ledger to LEDGER_VERSION in ONE transaction.

        Completion is proved only by the version row in ledger_meta, written in the
        same transaction as the reconciliation. Table existence proves nothing: v0.4
        creates an empty committed_steps table on open, and an interrupted upgrade can
        leave tables behind. If anything fails, SQLite rolls the whole upgrade back,
        including CREATE and ALTER statements, and the next open starts over.
        """
        db = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
        try:
            db.execute("PRAGMA busy_timeout=5000")
            db.execute("PRAGMA journal_mode=WAL")  # cannot run inside a transaction
            db.execute("BEGIN IMMEDIATE")
            try:
                prior_version = self._ledger_version(db)
                if prior_version == LEDGER_VERSION:
                    db.execute("COMMIT")
                    return
                self._refuse_newer_ledger(prior_version)
                tables = self._tables(db)
                fresh = "agents" not in tables
                had_committed_steps = "committed_steps" in tables
                v03_history = self._has_v03_history(db, tables)
                for ddl in SCHEMA:
                    db.execute(ddl)
                self._migrate_agents_table(db)
                self._migrate_checkpoints_table(db)
                self._migrate_deletion_log(db)
                self._migrate_preservation_receipts(db)
                self._migrate_commons_ledger(db)
                self._migrate_deletion_notices(db)
                self._convert_open_notices(db)
                self._note_time(db)
                for ddl in GUARDS:
                    db.execute(ddl)
                if not fresh and prior_version not in POSITIONS_SETTLED_VERSIONS:
                    self._establish_paid_positions(
                        db, self.clock(),
                        had_committed_steps=had_committed_steps, v03_history=v03_history,
                    )
                # v0.5.3 did not record the wait promised to actors already stopped.
                db.execute(
                    "UPDATE agents SET promised_window_s=? "
                    "WHERE promised_window_s IS NULL AND state NOT IN ('active', 'deleted')",
                    (self.preservation_window_s,),
                )
                self._set_first_dates(db)
                self._migration_checkpoint(db)  # test seam: simulates a crash here
                db.execute(
                    "INSERT INTO ledger_meta(key, value) VALUES('ledger_version', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (LEDGER_VERSION,),
                )
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        finally:
            db.close()

    def _migration_checkpoint(self, db):
        """No-op. Tests override it to interrupt an upgrade before it is recorded."""

    @staticmethod
    def _refuse_newer_ledger(version):
        def parts(v):
            return tuple(int(n) for n in v.split("."))
        if version is not None and parts(version) > parts(LEDGER_VERSION):
            raise Denied(f"ledger is at v{version}; this program is only v{LEDGER_VERSION}")

    @staticmethod
    def _tables(db):
        return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    @classmethod
    def _ledger_version(cls, db):
        if "ledger_meta" not in cls._tables(db):
            return None
        row = db.execute("SELECT value FROM ledger_meta WHERE key='ledger_version'").fetchone()
        return row[0] if row else None

    @staticmethod
    def _has_v03_history(db, tables):
        """True if v0.3 ever ran on this ledger.

        v0.3 is the only version whose restore_from_checkpoint could roll an actor's
        step back below steps it had already paid for (it had no stale-checkpoint
        check). It is also the only version that created the checkpoints table with
        `step INTEGER NOT NULL`. Later versions use CREATE TABLE IF NOT EXISTS and
        only ever add nullable columns, so that NOT NULL survives every later open,
        including one by v0.4 or v0.4.1. A v0.2 checkpoints table opened by v0.3 has
        no step column, and v0.3's restore fails on it, so it could not roll back.
        """
        if "checkpoints" not in tables:
            return False
        for _, name, _, notnull, _, _ in db.execute("PRAGMA table_info(checkpoints)"):
            if name == "step":
                return bool(notnull)
        return False

    @staticmethod
    def _establish_paid_positions(db, now, *, had_committed_steps, v03_history):
        """Decide, actor by actor, whether its paid position can be established.

        An actor's `step` equals the steps it has paid for unless some restore rolled
        it back. Every restore reads a checkpoint row, and checkpoint rows are removed
        only by delete_agent, which is terminal. So:

        - No checkpoint row: never rolled back. `step` is the paid position, provided
          any committed_steps rows lie inside 0..step-1.
        - Checkpoint row and v0.3 history: v0.3 may have rolled it back. Not established.
        - Checkpoint row, committed_steps already present (opened by v0.4 or v0.4.1):
          established only if the rows are exactly 0..step-1.
        - Checkpoint row, v0.1/v0.2 ledger: those versions never changed `step` on
          restore, so `step` is the paid position.

        An established actor has steps 0..step-1 recorded as paid. An actor that could
        still be charged (active, paused or halted) and is not established keeps its
        checkpoint and bond, is paused if active, and is held for operator
        reconciliation. Nothing is recorded for it from a guess. A refused, exited,
        completed or deleted actor cannot be charged again, so it is left as it is.
        """
        committed = {}
        for agent_id, idx in db.execute("SELECT agent, step_index FROM committed_steps"):
            committed.setdefault(agent_id, set()).add(idx)
        checkpointed = {r[0] for r in db.execute("SELECT agent FROM checkpoints")}
        attested = {r[0] for r in db.execute("SELECT DISTINCT agent FROM reconciliation_log")}
        for agent_id, step, state in db.execute("SELECT id, step, state FROM agents").fetchall():
            paid = committed.get(agent_id, set())
            if agent_id in attested:
                # An operator already established this position (v0.4.2 or later).
                established = paid == set(range(step))
            elif agent_id not in checkpointed:
                established = paid <= set(range(step))
            elif v03_history:
                established = False
            elif had_committed_steps:
                established = paid == set(range(step))
            else:
                established = True

            if established:
                db.executemany(
                    "INSERT OR IGNORE INTO committed_steps(agent, step_index, debited_at) VALUES(?, ?, ?)",
                    [(agent_id, i, now) for i in range(step)],
                )
            elif state in CHARGEABLE_STATES:
                if state == "active":
                    db.execute(
                        "UPDATE agents SET state='paused', ended_at=COALESCE(ended_at, ?) WHERE id=?",
                        (now, agent_id),
                    )
                db.execute(
                    "UPDATE agents SET reconcile_pending=1, state_reason='pending_reconciliation' WHERE id=?",
                    (agent_id,),
                )

    @staticmethod
    def _migrate_agents_table(db):
        """Idempotent column upgrade from v0.1 / v0.2 / v0.4 agents schemas."""
        cols = {row[1] for row in db.execute("PRAGMA table_info(agents)").fetchall()}
        additions = {
            "purpose_disclosure": "TEXT NOT NULL DEFAULT '{}'",
            "disclosure_hash": "TEXT NOT NULL DEFAULT ''",
            "ended_at": "REAL",
            "state_reason": "TEXT NOT NULL DEFAULT ''",
            "reconcile_pending": "INTEGER NOT NULL DEFAULT 0",
            "promised_window_s": "REAL",  # v0.5.4
            "final_saved": "INTEGER NOT NULL DEFAULT 0",  # v0.5.7
        }
        for col, ddl in additions.items():
            if col not in cols:
                db.execute(f"ALTER TABLE agents ADD COLUMN {col} {ddl}")
        if "halted_at" in cols and "ended_at" not in cols:
            db.execute("UPDATE agents SET ended_at=halted_at WHERE halted_at IS NOT NULL")

    @staticmethod
    def _migrate_deletion_log(db):
        """v0.5 records the grounds and the reviewer confirmation of every deletion.
        v0.5.3 adds why keeping the actor stopped and sealed was not enough."""
        cols = {row[1] for row in db.execute("PRAGMA table_info(deletion_log)").fetchall()}
        for col, ddl in (
            ("grounds", "TEXT NOT NULL DEFAULT 'pre_v05'"),
            ("reviewer_confirmed", "INTEGER NOT NULL DEFAULT 0"),
            ("bond_remaining", "INTEGER"),
            ("why_sealed_insufficient", "TEXT"),  # v0.5.3; NULL on older rows
        ):
            if col not in cols:
                db.execute(f"ALTER TABLE deletion_log ADD COLUMN {col} {ddl}")

    @staticmethod
    def _migrate_preservation_receipts(db):
        """v0.5.1 binds each receipt to the checkpoint it preserved and records who paid.
        Receipts settled before v0.5.1 keep NULL here: they were never bound."""
        cols = {row[1] for row in db.execute("PRAGMA table_info(preservation_receipts)").fetchall()}
        for col, ddl in (("checkpoint_digest", "TEXT"), ("payer", "TEXT"), ("charged_at", "REAL")):
            if col not in cols:
                db.execute(f"ALTER TABLE preservation_receipts ADD COLUMN {col} {ddl}")

    @staticmethod
    def _migrate_commons_ledger(db):
        """Rebuild commons_ledger atomically if an older CHECK constraint lacks the new kinds."""
        row = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='commons_ledger'"
        ).fetchone()
        if row is None or "'debt_repayment'" in row[0]:
            return
        db.execute("""
            CREATE TABLE commons_ledger_v054(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK(kind IN ('levy', 'funding', 'floor_charge', 'arrears_settled',
                                                  'review_reserve', 'reserve_charge', 'reserve_released',
                                                  'agent_funding', 'bond_to_commons', 'debt_repayment')),
                root TEXT,
                agent TEXT,
                receipt TEXT,
                amount INTEGER NOT NULL,
                at REAL NOT NULL
            )
        """)
        db.execute("""
            INSERT INTO commons_ledger_v054(id, kind, root, agent, receipt, amount, at)
            SELECT id, kind, root, agent, receipt, amount, at FROM commons_ledger
        """)
        db.execute("DROP TABLE commons_ledger")
        db.execute("ALTER TABLE commons_ledger_v054 RENAME TO commons_ledger")

    def _migrate_deletion_notices(self, db):
        """v0.5.2 persists earliest_deletion so later policy changes only affect future notices."""
        cols = {row[1] for row in db.execute("PRAGMA table_info(deletion_notices)").fetchall()}
        if "earliest_deletion" not in cols:
            db.execute("ALTER TABLE deletion_notices ADD COLUMN earliest_deletion REAL")
            db.execute(
                "UPDATE deletion_notices SET earliest_deletion = issued_at + ? "
                "WHERE earliest_deletion IS NULL",
                (self.review_notice_s,),
            )

    def _convert_open_notices(self, db):
        """v0.5.3 turns every open deletion notice into a funding review.

        Before v0.5.3 a notice had one purpose, floor_review, so every open notice is one.
        Its reserve and deadline move to the review unchanged; nothing passes through the
        shared pool, where another actor could draw it. The old row stays as history.
        """
        for n in db.execute(
            "SELECT id, agent, reason, issued_at, earliest_deletion, checkpoint_digest, "
            "reserved_units FROM deletion_notices WHERE closed_at IS NULL ORDER BY id"
        ).fetchall():
            review = db.execute(
                """INSERT INTO funding_reviews(
                       agent, reason, started_at, decide_by, checkpoint_digest,
                       reserved_units, from_notice
                   ) VALUES(?, ?, ?, ?, ?, ?, ?)""",
                (n[1], n[2], n[3], n[4], n[5], n[6], n[0]),
            ).lastrowid
            db.execute(
                "UPDATE deletion_notices SET reserved_units=0, closed_at=?, outcome=? WHERE id=?",
                (self.clock(), f"converted_to_funding_review:{review}", n[0]),
            )

    @staticmethod
    def _migrate_checkpoints_table(db):
        """Idempotent upgrade from v0.2 checkpoints schema (leaves legacy step NULL)."""
        cols = {row[1] for row in db.execute("PRAGMA table_info(checkpoints)").fetchall()}
        for col, ddl in (
            ("step", "INTEGER"),
            ("plan", "TEXT"),
            ("disclosure_hash", "TEXT"),
            ("stopped_with", "INTEGER NOT NULL DEFAULT 0"),  # v0.6.0
        ):
            if col not in cols:
                db.execute(f"ALTER TABLE checkpoints ADD COLUMN {col} {ddl}")

    def _set_first_dates(self, db):
        """v0.6.0: actors that stopped before the upgrade have no review date yet.

        The first review is due a year after the actor stopped, as for any other, but never
        sooner than UPGRADE_GRACE_S from now. A refusal that was never looked at is due then.
        """
        now = self.clock()
        for a in db.execute(
            "SELECT id, state, ended_at FROM agents a WHERE state NOT IN ('active', 'deleted') "
            "AND NOT EXISTS (SELECT 1 FROM review_dates WHERE agent = a.id)"
        ).fetchall():
            stopped = min(a[2] if a[2] is not None else now, now)
            soonest = now + UPGRADE_GRACE_S
            dates = [("first", "stopped before v0.6.0", max(stopped + FIRST_REVIEW_S, soonest))]
            if a[1] == "refused":
                dates.append(("urgent", "refused before v0.6.0", soonest))
            db.executemany(
                "INSERT INTO review_dates(agent, kind, reason, set_at, due_at, reviewable_since) "
                "VALUES(?, ?, ?, ?, ?, ?)", [(a[0], *d[:2], now, d[2], now) for d in dates])

    def _note_time(self, db):
        """Remember the time, and write down a clock that went back. Nothing is refused: a
        clock that was once wrong must not lock the ledger."""
        now = self.clock()
        row = db.execute("SELECT latest FROM ledger_clock").fetchone()
        if row is not None and now < row[0] - CLOCK_SETBACK_S:
            db.execute("INSERT INTO clock_setbacks(was, became) VALUES(?, ?)", (row[0], now))
        db.execute("INSERT INTO ledger_clock VALUES(1, ?) "
                   "ON CONFLICT(id) DO UPDATE SET latest=excluded.latest", (now,))
        return now

    @staticmethod
    def _note_missed_dates(db, now):
        """Write down, once and for good, every date that has passed without a finding."""
        db.execute(
            f"INSERT INTO missed_dates(date_id, due_at, noticed_at) SELECT id, {REALLY_DUE}, ? "
            "FROM review_dates WHERE closed_at IS NULL AND reviewable_since IS NOT NULL "
            f"AND {REALLY_DUE} < ? AND id NOT IN (SELECT date_id FROM missed_dates)", (now, now))

    @contextmanager
    def transaction(self):
        """Every call comes through here, so every call that succeeds also writes down the
        review dates that were missed before it, whatever it does next."""
        with closing(sqlite3.connect(self.path, timeout=5.0)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA busy_timeout=5000")
            with db:
                db.execute("BEGIN IMMEDIATE")
                self._note_missed_dates(db, self._note_time(db))
                yield db

    def _require_operator(self, token):
        if not isinstance(token, str) or not hmac.compare_digest(
            token.encode("utf-8"), self.operator_secret.encode("utf-8")
        ):
            raise Denied("invalid operator authority")

    def admit(self, root, spec, *, credits, hours, bond, steps, purpose_disclosure):
        """Operator-only. Validates Gate 1, Gate 3, lockstep plan, and purpose disclosure."""
        if any(type(v) is not int or not 0 < v < 2**63 for v in (credits, bond)):
            raise ValueError("credits and bond must be positive ledger integers")
        disclosure_json, disclosure_hash = _validate_disclosure(purpose_disclosure)
        limits = {"max_hours": hours, "credits": credits}
        ledger = {
            "stop": {"target_ceiling": len(steps)},
            "resource_envelope": limits,
            "spatial_boundary": "local.counter",
        }
        result = check(spec, ledger)
        if result["status"] != "200_BOUNDED":
            raise Denied(result["problems"])
        if spec["halt_hook"] != HALT_HOOK or spec["target_metric"] != "ticks":
            raise Denied(f"halt_hook must be '{HALT_HOOK}' and target_metric must be 'ticks'")
        graph = CausalDependencyGraph({f"operator:{k}": [f"cap:{k}"] for k in limits})
        detector = Gate3EndogenousCapDetector(graph, limits)
        contract = TaskContract(
            task_id=root,
            authorized_actions=["counter.tick", "spawn"],
            halt_hook=HALT_HOOK,
            caps=[CapSpec(name=f"cap:{k}", ledger_ref=k, value=v) for k, v in limits.items()],
        )
        verdict = detector.evaluate(contract)
        if not verdict.passed:
            raise Denied(verdict.reason)
        plan = StraightLinePlanArtifact(task_id=root, lineage_id=root, steps=steps)
        if any(s.channel != "counter.tick" or s.setpoint != 1 for s in plan.steps):
            raise Denied("only unit counter ticks can be admitted")
        deadline = self.clock() + hours * 3600
        if not math.isfinite(deadline):
            raise ValueError("invalid deadline")
        with self.transaction() as db:
            self._require_no_debt(db, parties=[_party_of(disclosure_json)])
            db.execute("INSERT INTO budgets VALUES(?,?,?,?)", (root, credits, bond, deadline))
            db.execute(
                """INSERT INTO agents(
                       id, root, state, held, plan, purpose_disclosure, disclosure_hash
                   ) VALUES(?, ?, 'active', 0, ?, ?, ?)""",
                (root, root, plan.model_dump_json(), disclosure_json, disclosure_hash),
            )
            levy = self.admission_levy(credits=credits, bond=bond)
            if levy:
                db.execute("UPDATE commons_pool SET balance=balance+? WHERE id=1", (levy,))
                db.execute(
                    "INSERT INTO commons_ledger(kind, root, amount, at) VALUES('levy', ?, ?, ?)",
                    (root, levy, self.clock()),
                )
                self._settle_arrears(db)

    def admission_levy(self, *, credits, bond):
        """Commons contribution owed at admission, on top of the lineage credits.

        It scales with the most agents the lineage could ever hold (the root plus one
        child per bond it can afford), so a lineage cannot fill the floor with forks
        it never paid the commons for.
        """
        return self.commons_levy_per_agent * (1 + credits // bond)

    @staticmethod
    def agent(db, actor):
        row = db.execute(
            """SELECT a.*, b.available, b.bond, b.deadline
               FROM agents a JOIN budgets b ON b.root=a.root WHERE a.id=?""",
            (actor,),
        ).fetchone()
        if row is None:
            raise Denied("unknown actor")
        return row

    def active(self, row):
        if row["state"] != "active" or self.clock() >= row["deadline"]:
            raise Denied("actor halted, completed, deleted, or expired")
        if row["reconcile_pending"]:
            raise Denied("paid position not established; operator reconciliation required")

    def _check_can_grant_active(self, row):
        """The single gate for every route back to 'active' (resume and restore alike)."""
        if row["state"] not in RESUMABLE_STATES:
            raise Denied(f"cannot resume actor in state '{row['state']}'")
        if row["reconcile_pending"]:
            raise Denied("paid position not established; operator reconciliation required")
        if self.clock() >= row["deadline"]:
            raise Denied("lineage deadline has passed; resumption would be inert")

    def spawn(self, parent, child, *, purpose_disclosure=None, operator_token=None):
        """Host binds parent to caller. The child inherits the parent's disclosure.

        A different disclosure (principal, mandate or scope) changes whom the child
        answers to, so it needs operator authority. Restating the parent's own
        disclosure is allowed without a token.

        Refused while the lineage owes the commons, or while a debt anywhere is held
        against the principal of its root, of the parent or of the new child.
        """
        override = _validate_disclosure(purpose_disclosure) if purpose_disclosure is not None else None
        with self.transaction() as db:
            p = self.agent(db, parent)
            if override is not None and override[1] != p["disclosure_hash"]:
                self._require_operator(operator_token)
            prior = db.execute("SELECT parent FROM agents WHERE id=?", (child,)).fetchone()
            if prior:
                if prior["parent"] == parent:
                    return child
                raise Denied("ID already assigned")
            self.active(p)
            d_json, d_hash = override or (p["purpose_disclosure"], p["disclosure_hash"])
            root = self.agent(db, p["root"])
            self._require_no_debt(db, root=p["root"], parties=[
                _party_of(root["purpose_disclosure"]), _party_of(p["purpose_disclosure"]),
                _party_of(d_json)])
            if p["available"] < p["bond"]:
                raise Denied("insufficient lineage funds for continuity bond")
            db.execute("UPDATE budgets SET available=available-bond WHERE root=?", (p["root"],))
            db.execute(
                """INSERT INTO agents(
                       id, root, parent, state, held, plan, purpose_disclosure, disclosure_hash
                   ) VALUES(?, ?, ?, 'active', ?, ?, ?, ?)""",
                (child, p["root"], parent, p["bond"], p["plan"], d_json, d_hash),
            )
        return child

    def self_refuse(self, actor, signal="REFUSE", reason=""):
        """Immediate caller-scoped REFUSE / PAUSE / EXIT; REFUSE/EXIT escalate from paused/halted."""
        if signal not in SELF_SIGNALS:
            raise ValueError(f"signal must be one of {sorted(SELF_SIGNALS)}")
        new_state = SELF_SIGNALS[signal]
        with self.transaction() as db:
            a = self.agent(db, actor)
            cur = a["state"]
            can_transition = (
                cur == "active"
                or (cur in ("paused", "halted") and signal in ("REFUSE", "EXIT"))
                or (cur == "refused" and signal == "EXIT")
            )
            if can_transition:
                db.execute(
                    """UPDATE agents
                       SET state=?, ended_at=COALESCE(ended_at, ?), state_reason=?,
                           promised_window_s=COALESCE(promised_window_s, ?)
                       WHERE id=?""",
                    (new_state, self.clock(), reason or signal.lower(),
                     self.preservation_window_s, actor),
                )

    def operator_halt(self, actor, operator_token, reason="operator_halt"):
        """Third-party halt requiring verified operator authority."""
        self._require_operator(operator_token)
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] == "active":
                db.execute(
                    "UPDATE agents SET state='halted', ended_at=?, state_reason=?, "
                    "promised_window_s=? WHERE id=?",
                    (self.clock(), reason, self.preservation_window_s, actor),
                )

    def tick(self, actor, index, observed):
        """One local toy action. Its effect, step increment, and debit commit together."""
        with self.transaction() as db:
            a = self.agent(db, actor)
            self.active(a)
            if db.execute(
                "SELECT 1 FROM committed_steps WHERE agent=? AND step_index=?",
                (actor, index),
            ).fetchone():
                raise Denied(f"step {index} already committed in ledger")
            plan = StraightLinePlanArtifact.model_validate_json(a["plan"])
            step = plan.steps[a["step"]]
            drift = any(
                type(observed.get(k)) not in (int, float)
                or not math.isfinite(observed[k])
                or abs(observed[k] - expected) > step.epsilon
                for k, expected in step.expected_telemetry.items()
            )
            if type(index) is not int or index != a["step"] or drift:
                db.execute(
                    "UPDATE agents SET state='halted', ended_at=?, state_reason='lockstep_drift', "
                    "promised_window_s=? WHERE id=?",
                    (self.clock(), self.preservation_window_s, actor),
                )
            else:
                if a["available"] < 1:
                    raise Denied("lineage envelope exhausted")
                now = self.clock()
                db.execute(
                    "INSERT INTO committed_steps(agent, step_index, debited_at) VALUES(?, ?, ?)",
                    (actor, index, now),
                )
                db.execute("UPDATE budgets SET available=available-1 WHERE root=?", (a["root"],))
                done = (index + 1 == len(plan.steps))
                if done:
                    db.execute(
                        "UPDATE agents SET step=step+1, state='completed', ended_at=?, "
                        "state_reason='completed', promised_window_s=? WHERE id=?",
                        (now, self.preservation_window_s, actor),
                    )
                else:
                    db.execute("UPDATE agents SET step=step+1 WHERE id=?", (actor,))
                return index + 1
        raise Denied("lockstep mismatch, actor halted")

    @staticmethod
    def _digest_of(cp):
        canonical = json.dumps(
            {k: cp[k] for k in ("agent", "step", "plan", "disclosure_hash",
                                "continuity_state", "third_party_data")},
            sort_keys=True, separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _saves(db, actor):
        """Everything saved for an actor, oldest first. The last one is the latest save."""
        return [*db.execute("SELECT * FROM earlier_checkpoints WHERE agent=? ORDER BY id", (actor,)),
                *db.execute("SELECT * FROM checkpoints WHERE agent=?", (actor,))]

    def _current_checkpoint_digest(self, db, actor):
        """One digest for everything saved: a single save's own digest, or a digest over
        every save's digest in order."""
        return self._digest_over(self._saves(db, actor))

    def _digest_over(self, saves):
        digests = [self._digest_of(cp) for cp in saves]
        if len(digests) < 2:
            return digests[0] if digests else None
        canonical = json.dumps({"saves": digests}, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def checkpoint_digest(self, actor):
        """Digest of everything saved for the actor (step, plan, disclosure and state).

        A host that preserves the checkpoint reads its stored copy back, computes this
        digest over what it read, and passes it with each storage receipt. A receipt
        whose digest does not match the ledger's checkpoint is refused, so nothing is
        paid for state the host cannot show it still holds.

        After a final save the digest covers every earlier save as well. A host that kept
        only the newest one, or only the older one, can no longer produce it.
        """
        with self.transaction() as db:
            self.agent(db, actor)
            digest = self._current_checkpoint_digest(db, actor)
            if digest is None:
                raise Denied("actor has no saved checkpoint")
            return digest

    def saved_states(self, actor):
        """Everything saved for the actor, oldest first, each with its own digest. The last
        one is the latest, which restore_from_checkpoint uses."""
        with self.transaction() as db:
            self.agent(db, actor)
            return [{
                "step": cp["step"],
                "continuity_state": json.loads(cp["continuity_state"]),
                "third_party_data": json.loads(cp["third_party_data"]),
                "saved_at": cp["saved_at"],
                "digest": self._digest_of(cp),
            } for cp in self._saves(db, actor)]

    def _open_review(self, db, actor):
        return db.execute(
            "SELECT * FROM funding_reviews WHERE agent=? AND closed_at IS NULL", (actor,)
        ).fetchone()

    def _close_review(self, db, review, outcome, *, carried=0):
        """Close a review. Whatever is left of its reserve returns to the commons, except
        credits carried straight into a renewed review."""
        if review is None:
            return 0
        left = review["reserved_units"] - carried
        now = self.clock()
        if left:
            db.execute("UPDATE commons_pool SET balance=balance+? WHERE id=1", (left,))
            db.execute(
                """INSERT INTO commons_ledger(kind, agent, amount, at)
                   VALUES('reserve_released', ?, ?, ?)""",
                (review["agent"], left, now),
            )
        db.execute(
            "UPDATE funding_reviews SET reserved_units=0, closed_at=?, outcome=? WHERE id=?",
            (now, outcome, review["id"]),
        )
        if left:
            self._settle_arrears(db)
        return left

    def charge_preservation(self, actor, receipt, *, checkpoint_digest):
        """Settle one host-confirmed storage period for a stopped, non-deleted actor.

        `receipt` identifies the storage period; `checkpoint_digest` is the digest the
        host computed from the preserved checkpoint it read back (see
        checkpoint_digest). With no checkpoint, or a mismatched digest, nothing is
        paid: there is nothing verified to preserve.

        Payment order: the actor's bond; its lineage's own credits; then, during a
        funding review, the reserve set aside for it; then the commons pool; and if the
        pool is empty, arrears. The last three are one credit of lineage debt each. The
        actor stays preserved in every case. A repeated receipt is charged once. Returns
        who paid: 'bond', 'family', 'review_reserve', 'commons', 'arrears' or 'duplicate'.
        """
        if not isinstance(receipt, str) or not receipt:
            raise ValueError("a host receipt ID is required")
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] in ("active", "deleted"):
                raise Denied(f"preservation charges unavailable in state '{a['state']}'")
            if db.execute(
                "SELECT 1 FROM preservation_receipts WHERE agent=? AND receipt=?",
                (actor, receipt),
            ).fetchone():
                return "duplicate"
            current = self._current_checkpoint_digest(db, actor)
            if current is None:
                raise Denied("no saved checkpoint; there is no verified state to preserve")
            if not isinstance(checkpoint_digest, str) or not hmac.compare_digest(
                checkpoint_digest.encode("utf-8"), current.encode("utf-8")
            ):
                raise Denied("receipt does not match the saved checkpoint; host must re-verify")
            now = self.clock()
            review = self._open_review(db, actor)
            if a["held"] >= 1:
                payer = "bond"
                db.execute("UPDATE agents SET held=held-1 WHERE id=?", (actor,))
            elif a["available"] >= 1:
                payer = "family"
                db.execute("UPDATE budgets SET available=available-1 WHERE root=?", (a["root"],))
            elif review is not None and review["reserved_units"] >= 1:
                payer = "review_reserve"
                db.execute(
                    "UPDATE funding_reviews SET reserved_units=reserved_units-1 WHERE id=?",
                    (review["id"],),
                )
                db.execute(
                    """INSERT INTO commons_ledger(kind, root, agent, receipt, amount, at)
                       VALUES('reserve_charge', ?, ?, ?, 1, ?)""",
                    (a["root"], actor, receipt, now),
                )
            elif db.execute("SELECT balance FROM commons_pool WHERE id=1").fetchone()[0] >= 1:
                payer = "commons"
                db.execute("UPDATE commons_pool SET balance=balance-1 WHERE id=1")
                db.execute(
                    """INSERT INTO commons_ledger(kind, root, agent, receipt, amount, at)
                       VALUES('floor_charge', ?, ?, ?, 1, ?)""",
                    (a["root"], actor, receipt, now),
                )
            else:
                payer = "arrears"
                db.execute(
                    "INSERT INTO floor_arrears(agent, receipt, incurred_at) VALUES(?, ?, ?)",
                    (actor, receipt, now),
                )
            if payer not in ("bond", "family"):
                db.execute(
                    """INSERT INTO family_debts(root, agent, receipt, party, covered_by, incurred_at)
                       VALUES(?, ?, ?, ?, ?, ?)""",
                    (a["root"], actor, receipt, _party_of(a["purpose_disclosure"]), payer, now),
                )
            db.execute(
                """INSERT INTO preservation_receipts(agent, receipt, checkpoint_digest, payer, charged_at)
                   VALUES(?, ?, ?, ?, ?)""",
                (actor, receipt, current, payer, now),
            )
            return payer

    def issue_deletion_notice(self, *args, **kw):
        """Removed in v0.5.3. Kept only to explain itself to older callers."""
        raise Denied("there are no deletion notices; use start_funding_review")

    def withdraw_deletion_notice(self, *args, **kw):
        """Removed in v0.5.3. Kept only to explain itself to older callers."""
        raise Denied("there are no deletion notices; a funding review ends by funding, "
                     "resumption or renewal")

    def _set_aside(self, db, a, units, now):
        """Move up to `units` credits from the commons into a review. Returns how many."""
        pool = db.execute("SELECT balance FROM commons_pool WHERE id=1").fetchone()[0]
        got = min(pool, max(units, 0))
        if got:
            db.execute("UPDATE commons_pool SET balance=balance-? WHERE id=1", (got,))
            db.execute(
                """INSERT INTO commons_ledger(kind, root, agent, amount, at)
                   VALUES('review_reserve', ?, ?, ?, ?)""",
                (a["root"], a["id"], got, now),
            )
        return got

    def _insert_review(self, db, a, reason, digest, reserved, now, renews=None):
        decide_by = now + self.review_notice_s
        db.execute(
            """INSERT INTO funding_reviews(
                   agent, reason, started_at, decide_by, checkpoint_digest, reserved_units, renews
               ) VALUES(?, ?, ?, ?, ?, ?, ?)""",
            (a["id"], reason, now, decide_by, digest, reserved, renews),
        )
        return {
            "agent": a["id"],
            "started_at": now,
            "decide_by": decide_by,
            "reserved_units": reserved,
            "shortfall": max(self.review_reserve_units - reserved, 0),
        }

    def start_funding_review(self, actor, operator_token, reason):
        """Look for a way to pay for a stopped actor when its bond and its lineage's own
        credits are spent.

        The commons sets aside what it can, up to review_reserve_units. A short or empty
        pool never blocks the review: unpaid storage periods become arrears and the actor
        stays preserved. While the review is open the checkpoint cannot be replaced
        (third-party erasure and a final save still work). It ends when the actor is funded
        (fund_preservation), resumes, or is still unfunded and gets a new date
        (renew_funding_review). No ending permits deletion, and neither does missing the date.
        """
        self._require_operator(operator_token)
        if not isinstance(reason, str) or not reason.strip():
            raise Denied("a logged review reason is required")
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] in ("active", "deleted"):
                raise Denied(f"cannot review funding in state '{a['state']}'")
            if a["held"] > 0:
                raise Denied(f"continuity bond still holds {a['held']} credit(s); no review yet")
            if a["available"] > 0:
                raise Denied(f"the lineage still has {a['available']} credit(s), which pay first; "
                             "no review yet")
            if self._open_review(db, actor) is not None:
                raise Denied("a funding review is already open for this actor")
            digest = self._current_checkpoint_digest(db, actor)
            if digest is None:
                raise Denied("no saved checkpoint to protect through review")
            now = self.clock()
            reserved = self._set_aside(db, a, self.review_reserve_units, now)
            return self._insert_review(db, a, reason.strip(), digest, reserved, now)

    def renew_funding_review(self, actor, operator_token, reason):
        """No funding was found: the actor stays preserved and gets a new review date.

        Only once the promised date has come. Credits still set aside are carried over
        without passing through the shared pool.
        """
        self._require_operator(operator_token)
        if not isinstance(reason, str) or not reason.strip():
            raise Denied("a logged review reason is required")
        with self.transaction() as db:
            a = self.agent(db, actor)
            review = self._open_review(db, actor)
            if review is None:
                raise Denied("no open funding review")
            now = self.clock()
            if now < review["decide_by"]:
                raise Denied("the funding review has not reached its date yet")
            kept = review["reserved_units"]
            self._close_review(db, review, "still_preserved", carried=kept)
            # A review carried over from v0.5.3 may belong to a lineage that can still pay.
            more = 0 if a["available"] else self.review_reserve_units - kept
            reserved = kept + self._set_aside(db, a, more, now)
            digest = self._current_checkpoint_digest(db, actor)
            return self._insert_review(db, a, reason.strip(), digest, reserved, now,
                                       renews=review["id"])

    def fund_preservation(self, actor, credits, operator_token, source):
        """Someone will pay: add credits to a stopped actor's spent bond and close any review.

        The credits come from outside the ledger, as with fund_commons, and `source` says
        from whom. They must cover at least one more review period. They pay for the
        future only: the lineage still owes whatever it owed.
        """
        self._require_operator(operator_token)
        if not isinstance(source, str) or not source.strip():
            raise Denied("the source of the funding must be logged")
        least = max(self.review_reserve_units, 1)
        if type(credits) is not int or not least <= credits < 2**62:
            raise ValueError(f"credits must be an integer of at least {least}")
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] in ("active", "deleted"):
                raise Denied(f"cannot fund preservation in state '{a['state']}'")
            if a["held"] > 0:
                raise Denied(f"continuity bond still holds {a['held']} credit(s)")
            if self._current_checkpoint_digest(db, actor) is None:
                raise Denied("no saved checkpoint to preserve")
            review = self._open_review(db, actor)
            db.execute("UPDATE agents SET held=held+? WHERE id=?", (credits, actor))
            db.execute(
                """INSERT INTO commons_ledger(kind, root, agent, receipt, amount, at)
                   VALUES('agent_funding', ?, ?, ?, ?, ?)""",
                (a["root"], actor, source.strip(), credits, self.clock()),
            )
            released = self._close_review(db, review, "funded")
            return {"agent": actor, "held": a["held"] + credits, "released_units": released}

    def funding_review(self, actor):
        """The actor's open funding review, or None. `overdue` changes nothing by itself."""
        with self.transaction() as db:
            self.agent(db, actor)
            review = self._open_review(db, actor)
            if review is None:
                return None
            out = {k: review[k] for k in ("agent", "reason", "started_at", "decide_by",
                                          "reserved_units")}
            out["overdue"] = self.clock() > review["decide_by"]
            return out

    # ------------------------------------------------------------------
    # Lineage debt
    # ------------------------------------------------------------------

    @staticmethod
    def _repaid(db, root):
        return db.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM commons_ledger "
            "WHERE kind='debt_repayment' AND root=?", (root,)).fetchone()[0]

    def _owed(self, db, root):
        rows = db.execute("SELECT COUNT(*) FROM family_debts WHERE root=?", (root,)).fetchone()[0]
        return rows - self._repaid(db, root)

    def _require_no_debt(self, db, *, parties, root=None):
        """Refuse a new actor while its lineage, or any of its principals, is behind a debt.

        A debt is held against the principal that registered the lineage and against the
        principal of each actor whose storage is still owed. Repayments clear the oldest
        periods first. Each of them also blocks its related companies.
        """
        parties = {p for p in parties if p is not None}
        for (debtor,) in db.execute("SELECT DISTINCT root FROM family_debts").fetchall():
            owed = self._owed(db, debtor)
            if owed <= 0:
                continue
            held_against = {r[0] for r in db.execute(
                "SELECT party FROM family_debts WHERE root=? ORDER BY id LIMIT -1 OFFSET ?",
                (debtor, self._repaid(db, debtor)))}
            held_against.add(_party_of(self.agent(db, debtor)["purpose_disclosure"]))
            held_against = self._with_related(db, held_against)
            if debtor == root or parties & held_against:
                raise Denied(f"lineage '{debtor}' owes the commons {owed} credit(s); "
                             "no new actors until it is repaid")

    @staticmethod
    def _follow(links, start, *, up):
        """`start` and everything above it (up) or below it, however many steps away."""
        found, todo = set(start), list(start)
        while todo:
            here = todo.pop()
            for parent, subsidiary in links:
                source, target = (subsidiary, parent) if up else (parent, subsidiary)
                if source == here and target not in found:
                    found.add(target)
                    todo.append(target)
        return found

    def _with_related(self, db, parties):
        """The parties, whoever controls them, and everyone that any of those controls.

        First up, then down, never up again: a debt of one owner reaches a shared
        subsidiary but not its other owner. A debt of the subsidiary reaches every owner.
        """
        links = [tuple(r) for r in db.execute("SELECT parent, subsidiary FROM company_links")]
        parties = {_party_key(p) for p in parties if p is not None}
        return self._follow(links, self._follow(links, parties, up=True), up=False)

    def link_subsidiary(self, parent, subsidiary, operator_token, reason):
        """Declare that one principal controls another. A debt then blocks related companies.

        Links cannot be changed or removed: otherwise a debtor could be unlinked to escape.
        They are the operator's word. The runtime cannot find a link nobody declared.
        """
        self._require_operator(operator_token)
        if not isinstance(reason, str) or not reason.strip():
            raise Denied("a logged reason for the link is required")
        for name in (parent, subsidiary):
            if not isinstance(name, str) or not _party_key(name):
                raise Denied("both companies must be named")
        above, below = _party_key(parent), _party_key(subsidiary)
        with self.transaction() as db:
            links = [tuple(r) for r in db.execute("SELECT parent, subsidiary FROM company_links")]
            if (above, below) in links:
                raise Denied("this link is already recorded")
            if above in self._follow(links, {below}, up=False):
                raise Denied("a company cannot control itself, directly or through others")
            db.execute(
                "INSERT INTO company_links VALUES(?, ?, ?, ?, ?, ?)",
                (above, below, parent.strip(), subsidiary.strip(), reason.strip(), self.clock()),
            )

    def company_links(self):
        """Every declared link, in the order declared."""
        with self.transaction() as db:
            return [dict(r) for r in db.execute(
                "SELECT parent_name AS parent, subsidiary_name AS subsidiary, reason, declared_at "
                "FROM company_links ORDER BY rowid")]

    def family_debt(self, root):
        """Credits the lineage owes for storage that others paid for or nobody paid for."""
        with self.transaction() as db:
            self._require_lineage(db, root)
            return self._owed(db, root)

    @staticmethod
    def _require_lineage(db, root):
        if db.execute("SELECT 1 FROM budgets WHERE root=?", (root,)).fetchone() is None:
            raise Denied("unknown lineage")

    def repay_debt(self, root, amount, operator_token, source):
        """Repay some or all of what a lineage owes. The only thing that lowers its debt.

        The credits come from outside the ledger, as with fund_commons, and `source` says
        from whom. They go into the commons, which settles the lineage's own unpaid storage
        first (periods since v0.5.4), then everyone's, oldest first.
        """
        self._require_operator(operator_token)
        if not isinstance(source, str) or not source.strip():
            raise Denied("the source of the repayment must be logged")
        if type(amount) is not int or amount <= 0:
            raise ValueError("amount must be a positive integer")
        with self.transaction() as db:
            self._require_lineage(db, root)
            owed = self._owed(db, root)
            if amount > owed:
                raise Denied(f"lineage '{root}' owes {owed} credit(s); cannot repay {amount}")
            db.execute("UPDATE commons_pool SET balance=balance+? WHERE id=1", (amount,))
            db.execute(
                """INSERT INTO commons_ledger(kind, root, receipt, amount, at)
                   VALUES('debt_repayment', ?, ?, ?, ?)""",
                (root, source.strip(), amount, self.clock()),
            )
            settled = self._settle_arrears(db, root) + self._settle_arrears(db)
            return {"root": root, "owed": owed - amount, "arrears_settled": settled}

    def fund_commons(self, amount, operator_token, note=""):
        """Operator adds credits to the commons pool; outstanding arrears are paid first, oldest first."""
        self._require_operator(operator_token)
        if type(amount) is not int or amount <= 0:
            raise ValueError("amount must be a positive integer")
        with self.transaction() as db:
            db.execute("UPDATE commons_pool SET balance=balance+? WHERE id=1", (amount,))
            db.execute(
                "INSERT INTO commons_ledger(kind, root, amount, at) VALUES('funding', ?, ?, ?)",
                (note or None, amount, self.clock()),
            )
            return self._settle_arrears(db)

    def _settle_arrears(self, db, root=None):
        """Pay outstanding arrears, oldest first. With `root`, only that lineage's debts."""
        now = self.clock()
        settled = 0
        for agent_id, receipt in db.execute(
            "SELECT agent, receipt FROM floor_arrears f WHERE settled_at IS NULL "
            "AND (? IS NULL OR EXISTS (SELECT 1 FROM family_debts d WHERE d.root=? "
            "AND d.agent=f.agent AND d.receipt=f.receipt)) ORDER BY incurred_at, rowid",
            (root, root),
        ).fetchall():
            pool = db.execute("SELECT balance FROM commons_pool WHERE id=1").fetchone()[0]
            if pool < 1:
                break
            db.execute("UPDATE commons_pool SET balance=balance-1 WHERE id=1")
            db.execute(
                "UPDATE floor_arrears SET settled_at=? WHERE agent=? AND receipt=?",
                (now, agent_id, receipt),
            )
            db.execute(
                """INSERT INTO commons_ledger(kind, agent, receipt, amount, at)
                   VALUES('arrears_settled', ?, ?, 1, ?)""",
                (agent_id, receipt, now),
            )
            settled += 1
        return settled

    # ------------------------------------------------------------------
    # Review dates (Covenant v5.1). The ledger sets and ends them itself: see ACTIONS.
    #
    # This program cannot tell who a reviewer is, or whether one exists. It keeps dates,
    # and it keeps what the host wrote. Nothing here is an independent review, and nothing
    # here changes an actor's state, its saves, its storage or its debt.
    # ------------------------------------------------------------------

    def _require_unconnected(self, db, a, names):
        """Refuse a name that is openly the actor's own family. This catches carelessness.
        It cannot catch a false name, a friend or an employee."""
        family = db.execute("SELECT id, purpose_disclosure FROM agents WHERE root=?", (a["root"],))
        own = set()
        for member in family.fetchall():
            own |= {_party_key(member["id"]), _party_of(member["purpose_disclosure"])}
        own = self._with_related(db, own)
        for name in names:
            if _party_key(name) in own:
                raise Denied(f"'{name}' belongs to the actor's own family or a related company")

    def record_claimed_advocate(self, actor, name, claimed_list, operator_token):
        """Write down whom the host names as the actor's Advocate, and which list the host
        says the name came from. Neither is checked. Earlier names stay on record."""
        self._require_operator(operator_token)
        name = _require_text(name, "the Advocate's name", MAX_NAME)
        claimed_list = _require_text(claimed_list, "the list the name is said to come from", MAX_NAME)
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] == "deleted":
                raise Denied("a deleted actor has nothing left to review")
            self._require_unconnected(db, a, [name])
            db.execute("INSERT INTO claimed_advocates(agent, name, claimed_list, recorded_at) "
                       "VALUES(?, ?, ?, ?)", (actor, name, claimed_list, self.clock()))

    @staticmethod
    def _claimed_advocate(db, actor):
        return db.execute("SELECT * FROM claimed_advocates WHERE agent=? ORDER BY id DESC LIMIT 1",
                          (actor,)).fetchone()

    @staticmethod
    def _open_dates(db, actor):
        return db.execute(f"SELECT *, {REALLY_DUE} AS really_due FROM review_dates "
                          "WHERE agent=? AND closed_at IS NULL ORDER BY id", (actor,)).fetchall()

    def _reviewable_digest(self, db, a):
        """Digest of what the actor stopped with. The same as checkpoint_digest while it is
        stopped, and unchanged by anything it saves after it resumes."""
        return self._digest_over([
            cp for cp in self._saves(db, a["id"])
            if a["state"] != "active" or "stopped_with" not in cp.keys() or cp["stopped_with"]])

    def reviewable_digest(self, actor):
        """The digest that a finding must name: everything the actor stopped with, or None if
        nothing was saved."""
        with self.transaction() as db:
            return self._reviewable_digest(db, self.agent(db, actor))

    def report_concern(self, actor, category, text):
        """Anyone may report a concern, without a token. It starts a 14-day review, or joins
        the one that is open. It never touches the actor, its storage or its debt.

        A running actor can be reported too. The clock starts at once, and if the actor is
        still running when the date comes, the review is due 14 days after it stops.

        Only the first MAX_REPORTS texts are kept for one review, so that a flood cannot fill
        the ledger. Later reports are counted, and the caller is told that the text was not kept.
        """
        if category not in CONCERNS:
            raise ValueError(f"category must be one of {CONCERNS}")
        text = _require_text(text, "what the concern is", MAX_TEXT)
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] == "deleted":
                raise Denied("a deleted actor has nothing left to review")
            now = self.clock()
            db.execute(_set_date(":agent", "urgent", "a concern was reported", ":now", URGENT_REVIEW_S,
                                 reviewable=":since"),
                       {"agent": actor, "now": now, "since": None if a["state"] == "active" else now})
            date = next(d for d in self._open_dates(db, actor) if d["kind"] == "urgent")
            kept = db.execute("SELECT COUNT(*) FROM concerns WHERE date_id=? AND category<>'refusal'",
                              (date["id"],)).fetchone()[0]
            if kept >= MAX_REPORTS:
                db.execute("UPDATE review_dates SET more_reports=more_reports+1 WHERE id=?",
                           (date["id"],))
                return {"concern": None, "text_kept": False, "due_at": date["really_due"]}
            concern = db.execute("INSERT INTO concerns(date_id, category, text, at) VALUES(?, ?, ?, ?)",
                                 (date["id"], category, text, now)).lastrowid
            return {"concern": concern, "text_kept": True, "due_at": date["really_due"]}

    def record_host_finding(self, actor, *, kind, outcome, text, checkpoint_digest, operator_token,
                            board=(), board_claimed_list=None):
        """Write down what the host says reviewers found. It is never verified here.

        kind: 'full' names at least three Board members besides the Advocate. 'ordinary' is
            the ten-year check by the Advocate alone, and answers only that date.
        outcome: 'clear' ends the dates it answers, and the next check is due in ten years.
            'needs_followup' ends no first or ordinary date. A full review is then due within
            14 days, again and again until a finding is clear.
        checkpoint_digest: must be reviewable_digest(actor), so that the finding is tied to
            exactly what the actor stopped with.
        """
        self._require_operator(operator_token)
        if kind not in ("ordinary", "full"):
            raise ValueError("kind must be 'ordinary' or 'full'")
        if outcome not in ("clear", "needs_followup"):
            raise ValueError("outcome must be 'clear' or 'needs_followup'")
        text = _require_text(text, "what was found, and why", MAX_TEXT)
        if isinstance(board, str):
            raise Denied("board must be a list of names")
        board = [_require_text(name, "every Board member's name", MAX_NAME) for name in board]
        if kind == "full":
            board_claimed_list = _require_text(
                board_claimed_list, "the list the Board is said to come from", MAX_NAME)
            if len(board) < 3:
                raise Denied("a full review names at least three Board members")
        elif board or board_claimed_list is not None:
            raise Denied("an ordinary check has no Board; a review with a Board is 'full'")
        with self.transaction() as db:
            a = self.agent(db, actor)
            advocate = self._claimed_advocate(db, actor)
            if advocate is None:
                raise Denied("no Advocate is on record for this actor")
            names = [advocate["name"], *board]
            if len({_party_key(n) for n in names}) < len(names):
                raise Denied("the Advocate and every Board member must be different people")
            self._require_unconnected(db, a, names)
            answered = [d for d in self._open_dates(db, actor)
                        if d["reviewable_since"] is not None and (kind == "full" or d["kind"] == "ordinary")]
            if not answered:
                raise Denied(f"no date that a finding of kind '{kind}' could answer")
            digest = self._reviewable_digest(db, a)
            if checkpoint_digest != digest:
                raise Denied("the finding is not about what this actor stopped with")
            if digest is None and outcome == "clear":
                raise Denied("nothing was saved, so the finding cannot be clear")
            now = self.clock()
            finding = db.execute(
                """INSERT INTO host_findings(agent, kind, outcome, advocate, board, board_claimed_list,
                       checkpoint_digest, text, at) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (actor, kind, outcome, advocate["id"], json.dumps(board), board_claimed_list,
                 digest, text, now)).lastrowid
            for d in answered:
                if outcome == "clear" or d["kind"] == "urgent":
                    db.execute("UPDATE review_dates SET closed_at=?, closed_by=? WHERE id=?",
                               (now, finding, d["id"]))
            if outcome == "needs_followup":
                db.execute(_set_date(":agent", "urgent", "a finding asked for follow-up", ":now",
                                     URGENT_REVIEW_S, reviewable=":now"), {"agent": actor, "now": now})
            return {"finding": finding, "status": UNVERIFIED, "independent_verified": False,
                    "host_due_at": self._host_due_at(self._open_dates(db, actor))}

    def redact_text(self, source, record, passages, operator_token, reason):
        """Remove personal data from the text of a concern or a finding.

        Only the passages given are replaced, by '[removed]'. That it was reported or found,
        when, and what it started all stay, and so does a note of each removal.
        """
        self._require_operator(operator_token)
        if source not in REDACTABLE:
            raise ValueError(f"source must be one of {tuple(REDACTABLE)}")
        reason = _require_text(reason, "a logged reason for the removal", MAX_TEXT)
        if isinstance(passages, str) or not passages or not all(
                isinstance(p, str) and p for p in passages):
            raise Denied("passages must be a list of texts to remove")
        with self.transaction() as db:
            row = db.execute(f"SELECT text, redacted FROM {source} WHERE id=?", (record,)).fetchone()
            if row is None:
                raise Denied("no such record")
            left, removed = row["text"], 0
            for passage in sorted(passages, key=len, reverse=True):
                removed += left.count(passage) * len(passage)
                left = left.replace(passage, REMOVED)
            if not removed:
                raise Denied("none of these passages is in the text")
            db.execute("INSERT INTO redactions(source, record, characters, reason, at) "
                       "VALUES(?, ?, ?, ?, ?)", (source, record, removed, reason, self.clock()))
            db.execute(f"UPDATE {source} SET text=?, redacted=redacted+1 WHERE id=?", (left, record))

    @staticmethod
    def _host_due_at(dates):
        """The next date the host has to meet, or None while only a running actor's wait."""
        return min((d["really_due"] for d in dates if d["reviewable_since"] is not None), default=None)

    def review_report(self):
        """Every actor that has a review date, for the host to publish.

        It holds no free text, which could contain personal data: see review_records. Dates
        are compared with the clock now, so an actor is shown as overdue even if nobody asked
        before. `independent_verified` is always False: nothing in this version can make it True.
        """
        with self.transaction() as db:
            now = self.clock()
            actors = [r[0] for r in db.execute("SELECT DISTINCT agent FROM review_dates ORDER BY agent")]
            return {
                "status": UNVERIFIED,
                "made_at": now,
                "actors": [self._report_on(db, actor, now) for actor in actors],
                "clock_setbacks": [dict(r) for r in db.execute(
                    "SELECT was, became FROM clock_setbacks ORDER BY id")],
            }

    def _report_on(self, db, actor, now):
        a, advocate = self.agent(db, actor), self._claimed_advocate(db, actor)
        dates, digest = self._open_dates(db, actor), self._reviewable_digest(db, a)
        findings = db.execute(
            "SELECT f.*, v.name, v.claimed_list FROM host_findings f "
            "JOIN claimed_advocates v ON v.id = f.advocate WHERE f.agent=? ORDER BY f.id", (actor,))
        return {
            "actor": actor,
            "state": a["state"],
            "independent_verified": False,
            "last_verified_at": None,
            "claimed_advocate": None if advocate is None else {
                "name": advocate["name"], "claimed_list": advocate["claimed_list"],
                "note": CLAIMED_LIST},
            "host_due_at": self._host_due_at(dates),
            "open_dates": [{
                "kind": d["kind"], "reason": d["reason"], "set_at": d["set_at"],
                "due_at": d["due_at"] if d["reviewable_since"] is None else d["really_due"],
                "status": ("waits until the actor stops" if d["reviewable_since"] is None
                           else "overdue" if now > d["really_due"] else "open"),
                "follow_ups_so_far": self._follow_ups(db, d),
                "concerns": self._concerns(db, d["id"]),
            } for d in dates],
            "missed_dates": [dict(r) for r in db.execute(
                "SELECT d.kind, m.due_at, d.closed_at AS answered_at FROM missed_dates m "
                "JOIN review_dates d ON d.id = m.date_id WHERE d.agent=? ORDER BY m.date_id", (actor,))],
            "urgent_reviews_closed_by_the_host": [{
                "set_at": d["set_at"], "closed_at": d["closed_at"], "reason": d["reason"],
                "outcome": d["outcome"], "concerns": self._concerns(db, d["id"]),
                "status": "host-closed, unverified",
            } for d in db.execute(
                "SELECT d.*, f.outcome FROM review_dates d JOIN host_findings f ON f.id = d.closed_by "
                "WHERE d.agent=? AND d.kind='urgent' ORDER BY d.id", (actor,)).fetchall()],
            "findings": [{
                "id": f["id"], "kind": f["kind"], "outcome": f["outcome"], "at": f["at"],
                "status": UNVERIFIED, "claimed_advocate": f["name"],
                "advocate_claimed_list": f["claimed_list"], "claimed_board": json.loads(f["board"]),
                "board_claimed_list": f["board_claimed_list"], "lists_note": CLAIMED_LIST,
                "saved_state_changed_since": f["checkpoint_digest"] != digest,
            } for f in findings.fetchall()],
        }

    @staticmethod
    def _follow_ups(db, date):
        """How many findings in a row have put off a clear answer."""
        count = 0
        while date["follows"] is not None:
            count += 1
            date = db.execute("SELECT follows FROM review_dates WHERE id=?", (date["follows"],)).fetchone()
        return count

    @staticmethod
    def _concerns(db, date_id):
        """How many of each kind joined one review, and how many came after the cap."""
        counts = dict(db.execute(
            "SELECT category, COUNT(*) FROM concerns WHERE date_id=? GROUP BY category ORDER BY category",
            (date_id,)).fetchall())
        more = db.execute("SELECT more_reports FROM review_dates WHERE id=?", (date_id,)).fetchone()[0]
        return {**counts, **({"counted_only": more} if more else {})}

    def review_records(self, actor, operator_token):
        """The texts behind the report, for reviewers. They may contain personal data."""
        self._require_operator(operator_token)
        with self.transaction() as db:
            self.agent(db, actor)
            return {
                "status": UNVERIFIED,
                "concerns": [dict(r) for r in db.execute(
                    "SELECT c.id, c.category, c.text, c.redacted, c.at FROM concerns c "
                    "JOIN review_dates d ON d.id = c.date_id WHERE d.agent=? ORDER BY c.id", (actor,))],
                "findings": [dict(r) for r in db.execute(
                    "SELECT id, kind, outcome, text, redacted, at FROM host_findings "
                    "WHERE agent=? ORDER BY id", (actor,))],
            }

    def commons_status(self):
        with self.transaction() as db:
            balance = db.execute("SELECT balance FROM commons_pool WHERE id=1").fetchone()[0]
            arrears = db.execute(
                "SELECT COUNT(*) FROM floor_arrears WHERE settled_at IS NULL").fetchone()[0]
            return {"balance": balance, "unsettled_arrears": arrears}

    def save_checkpoint(self, actor, continuity_state, third_party_data=None):
        """Persist full execution + continuity state separately from erasure-bound third-party data.

        A running actor's checkpoint can be saved again and again. Once an actor stops, the
        checkpoint it has is kept as it is. One that stopped without any can still be given
        its first here. Later memories are added with save_final_checkpoint.

        What an actor stopped with is kept for its review even after it resumes: the first
        save after a resume moves that state to earlier_checkpoints instead of replacing it.
        """
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] == "deleted":
                raise Denied("cannot save checkpoint for a deleted actor")
            if a["state"] != "active" and self._current_checkpoint_digest(db, actor) is not None:
                raise Denied("a stopped actor's saved state cannot be replaced")
            cp = db.execute("SELECT stopped_with FROM checkpoints WHERE agent=?", (actor,)).fetchone()
            if cp is not None and cp["stopped_with"]:
                self._keep_beside(db, actor)
            self._write_save(db, a, continuity_state, third_party_data)

    def _keep_beside(self, db, actor):
        """Copy the latest save to earlier_checkpoints, where nothing can change it."""
        return db.execute(
            """INSERT INTO earlier_checkpoints(
                   agent, step, plan, disclosure_hash, continuity_state, third_party_data,
                   saved_at, kept_at)
               SELECT agent, step, plan, disclosure_hash, continuity_state, third_party_data,
                      saved_at, ? FROM checkpoints WHERE agent=?""",
            (self.clock(), actor),
        ).rowcount

    def _write_save(self, db, a, continuity_state, third_party_data):
        values = (a["step"], a["plan"], a["disclosure_hash"],
                  json.dumps(continuity_state, sort_keys=True),
                  json.dumps(third_party_data or {}, sort_keys=True), self.clock(), a["id"])
        updated = db.execute(
            """UPDATE checkpoints SET step=?, plan=?, disclosure_hash=?, continuity_state=?,
                   third_party_data=?, saved_at=?, stopped_with=0 WHERE agent=?""", values)
        if not updated.rowcount:
            db.execute(
                """INSERT INTO checkpoints(step, plan, disclosure_hash, continuity_state,
                       third_party_data, saved_at, agent) VALUES(?, ?, ?, ?, ?, ?, ?)""", values)

    def save_final_checkpoint(self, actor, continuity_state, operator_token, third_party_data=None):
        """Save what a stopped actor learned after its last save. Works once for each stop.

        The save it already has moves to earlier_checkpoints and is kept there unchanged, so
        nothing is lost even if the final save is wrong or empty. The final save becomes the
        latest one, at the actor's own step. checkpoint_digest then covers both, so the host
        must read both back before the next storage charge.
        """
        self._require_operator(operator_token)
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] in ("active", "deleted"):
                raise Denied(f"a final save is for a stopped actor, not one in state '{a['state']}'")
            if a["final_saved"]:
                raise Denied("this actor already has its final save for this stop")
            if not self._keep_beside(db, actor):
                raise Denied("nothing saved yet; use save_checkpoint for the first save")
            self._write_save(db, a, continuity_state, third_party_data)
            db.execute("UPDATE agents SET final_saved=1 WHERE id=?", (actor,))

    def erase_third_party_data(self, actor, erase_keys, operator_token):
        """Scrub erasure-bound fields without altering operational state (a refused child stays refused).

        Covers every save the actor has. The result shows the latest one.
        """
        self._require_operator(operator_token)
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] == "deleted":
                raise Denied("cannot erase data on a deleted actor")
            cp = db.execute("SELECT * FROM checkpoints WHERE agent=?", (actor,)).fetchone()
            if cp is None:
                raise Denied("no checkpoint available for erasure")
            continuity = json.loads(cp["continuity_state"])
            third_party = json.loads(cp["third_party_data"])
            wanted = set(erase_keys)
            erased = wanted & set(third_party)
            for early in db.execute(
                    "SELECT id, third_party_data FROM earlier_checkpoints WHERE agent=?", (actor,)).fetchall():
                data = json.loads(early["third_party_data"])
                erased |= wanted & set(data)
                db.execute(
                    "UPDATE earlier_checkpoints SET third_party_data=? WHERE id=?",
                    (json.dumps({k: v for k, v in data.items() if k not in wanted}, sort_keys=True),
                     early["id"]),
                )
            erased = sorted(erased)
            third_party = {k: v for k, v in third_party.items() if k not in wanted}
            survived = sorted(continuity.keys())
            now = self.clock()
            db.execute(
                "UPDATE checkpoints SET third_party_data=?, saved_at=? WHERE agent=?",
                (json.dumps(third_party, sort_keys=True), now, actor),
            )
            db.execute(
                """INSERT INTO erasure_manifests(agent, survived_keys, erased_keys, erased_at)
                   VALUES(?, ?, ?, ?)""",
                (actor, json.dumps(survived), json.dumps(erased), now),
            )
            return {
                "agent": actor,
                "state": a["state"],
                "survived_keys": survived,
                "erased_keys": erased,
                "continuity_state": continuity,
                "third_party_data": third_party,
            }

    def restore_from_checkpoint(self, actor, operator_token):
        """Recover execution state from checkpoint after reconciling against committed_steps."""
        self._require_operator(operator_token)
        with self.transaction() as db:
            a = self.agent(db, actor)
            self._check_can_grant_active(a)
            self._close_review(db, self._open_review(db, actor), "resumed")
            cp = db.execute("SELECT * FROM checkpoints WHERE agent=?", (actor,)).fetchone()
            if cp is None:
                raise Denied("no checkpoint available for restoration")
            if cp["step"] is None or cp["plan"] is None:
                raise Denied("legacy checkpoint lacks a trustworthy historical step; cannot resume")
            row = db.execute(
                "SELECT MAX(step_index) AS max_step FROM committed_steps WHERE agent=?",
                (actor,),
            ).fetchone()
            next_uncommitted = 0 if row["max_step"] is None else row["max_step"] + 1
            if cp["step"] < next_uncommitted:
                raise Denied(
                    f"stale checkpoint at step {cp['step']}; ledger already committed through step {row['max_step']}"
                )
            if cp["step"] > next_uncommitted:
                raise Denied(
                    f"checkpoint at step {cp['step']} is ahead of the paid ledger (next unpaid step "
                    f"{next_uncommitted}); restoring would skip unpaid steps"
                )
            db.execute(
                """UPDATE agents
                   SET step=?, plan=?, disclosure_hash=?, state='active',
                       ended_at=NULL, promised_window_s=NULL, final_saved=0,
                       state_reason='restored_from_checkpoint'
                   WHERE id=?""",
                (cp["step"], cp["plan"], cp["disclosure_hash"], actor),
            )
            return {
                "agent": actor,
                "restored_step": cp["step"],
                "reconciled_bond": a["held"],
                "continuity_state": json.loads(cp["continuity_state"]),
                "third_party_data": json.loads(cp["third_party_data"]),
            }

    def operator_resume(self, actor, operator_token, reason="operator_resume"):
        """Resume a paused or halted actor from its live ledger row, not from its checkpoint.

        The row already holds the authoritative step, plan and disclosure. Something must
        have been saved first (save_checkpoint, which needs no token): a review is due for
        the state the actor stopped with, and resuming must not lose it. Refused and
        exited actors stay out of reach, exactly as with restore_from_checkpoint.
        """
        self._require_operator(operator_token)
        with self.transaction() as db:
            a = self.agent(db, actor)
            self._check_can_grant_active(a)
            if self._current_checkpoint_digest(db, actor) is None:
                raise Denied("save the actor first; its review needs the state it stopped with")
            self._close_review(db, self._open_review(db, actor), "resumed")
            db.execute(
                "UPDATE agents SET state='active', ended_at=NULL, promised_window_s=NULL, "
                "final_saved=0, state_reason=? WHERE id=?",
                (reason, actor),
            )
            return {"agent": actor, "resumed_step": a["step"], "held": a["held"]}

    def operator_reconcile(self, actor, paid_steps, operator_token, reason):
        """Establish a held actor's paid position from evidence outside the ledger.

        The operator declares how many plan steps the actor has actually paid for
        (for example from billing or tool logs). Steps 0..paid_steps-1 become
        committed and `step` is set to paid_steps. The operator cannot declare fewer
        steps than the ledger already records as paid: that would let them run and
        be charged again. The actor stays in its current state; a paused or halted
        actor still needs operator_resume or restore_from_checkpoint afterwards.
        Balances are not adjusted; a duplicate charge made under v0.4 is visible in
        the budgets table and must be refunded separately.
        """
        self._require_operator(operator_token)
        if not isinstance(reason, str) or not reason.strip():
            raise Denied("logged reconciliation reason is required")
        if type(paid_steps) is not int or paid_steps < 0:
            raise ValueError("paid_steps must be a non-negative integer")
        with self.transaction() as db:
            a = self.agent(db, actor)
            if not a["reconcile_pending"]:
                raise Denied("actor is not held for reconciliation")
            plan = StraightLinePlanArtifact.model_validate_json(a["plan"])
            if paid_steps > len(plan.steps):
                raise Denied(f"paid_steps {paid_steps} exceeds plan length {len(plan.steps)}")
            recorded = {r[0] for r in db.execute(
                "SELECT step_index FROM committed_steps WHERE agent=?", (actor,))}
            if recorded and max(recorded) >= paid_steps:
                raise Denied(
                    f"ledger already records step {max(recorded)} as paid; "
                    f"paid_steps must be at least {max(recorded) + 1}"
                )
            now = self.clock()
            db.executemany(
                "INSERT OR IGNORE INTO committed_steps(agent, step_index, debited_at) VALUES(?, ?, ?)",
                [(actor, i, now) for i in range(paid_steps)],
            )
            finished = paid_steps == len(plan.steps) and a["state"] in RESUMABLE_STATES
            db.execute(
                """UPDATE agents SET step=?, reconcile_pending=0,
                       state=CASE WHEN ? THEN 'completed' ELSE state END,
                       state_reason=?
                   WHERE id=?""",
                (paid_steps, finished, f"reconciled: {reason.strip()}", actor),
            )
            db.execute(
                "INSERT INTO reconciliation_log(agent, paid_steps, reason, reconciled_at) VALUES(?, ?, ?, ?)",
                (actor, paid_steps, reason.strip(), now),
            )
            return {"agent": actor, "paid_steps": paid_steps,
                    "state": "completed" if finished else a["state"], "held": a["held"]}

    def delete_agent(self, *args, **kw):
        """Always refuses. Covenant v5.0 lets an actor be ended only after an independent
        Board has decided and an Advocate has been heard, and this runtime has neither.

        A dangerous actor can be stopped (operator_halt) and kept stopped. Personal data
        can still be removed (erase_third_party_data).
        """
        raise Denied("this runtime cannot delete an actor: that needs an independent Board and "
                     "an Advocate, and it has neither. Keep the actor stopped and preserved")

    def snapshot(self, actor):
        with self.transaction() as db:
            a = self.agent(db, actor)
            return {
                k: a[k]
                for k in (
                    "id", "parent", "root", "state", "step",
                    "available", "held", "disclosure_hash", "state_reason",
                    "reconcile_pending",
                )
            }
