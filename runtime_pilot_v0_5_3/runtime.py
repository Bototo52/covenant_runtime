"""Trusted host-side adapter for a single-runtime, one-credit counter tool (v0.5.3)."""
import hashlib
import hmac
import json
import math
import re
import sqlite3
import time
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


LEDGER_VERSION = "0.5.3"
# Ledgers at these versions already had every paid position established (by the
# upgrade or by operator_reconcile); the position check must not run again.
POSITIONS_SETTLED_VERSIONS = {"0.4.3", "0.5.0", "0.5.1", "0.5.2", "0.5.3"}

# The only deletion grounds, whether or not the actor has money left. Every deletion
# also needs a logged reason, an elapsed preservation window and an independent
# reviewer's confirmation. Running out of money never adds a ground.
DELETION_GROUNDS = {"legal_compulsion", "safety_finding"}

# Money is never a safety reason. This list is deliberately strict: a real safety reason can
# be reworded without these words. It cannot catch every disguise, so the reviewer still must.
MONEY_WORDS = re.compile(
    r"\b(arrears|debts?|indebted|owe[sd]?|owing|unpaid|overdue|paid|pay(s|ing|ments?)?|"
    r"money|funds?|funded|funding|unfunded|underfunded|credits?|bonds?|"
    r"costs?|costly|expens\w+|cheap\w*|afford\w*|unafford\w*|budgets?|bill(s|ed|ing)?|"
    r"fees?|price[sd]?|pricey|insolven\w*|bankrupt\w*|pool|commons)\b"
)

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
           reconcile_pending INTEGER NOT NULL DEFAULT 0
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
           saved_at REAL NOT NULL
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
                                             'agent_funding', 'bond_to_commons')),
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
)


# Rules the ledger itself enforces, so that an older program opening it cannot use the
# removed route. Created after the columns they mention exist.
GUARDS = (
    """CREATE TRIGGER IF NOT EXISTS no_return_to_older_versions BEFORE INSERT ON ledger_meta
       WHEN NEW.key = 'ledger_version'
            AND NEW.value IN ('0.4.1', '0.4.2', '0.4.3', '0.5.0', '0.5.1', '0.5.2')
       BEGIN SELECT RAISE(ABORT, 'this ledger needs v0.5.3 or later'); END""",
    """CREATE TRIGGER IF NOT EXISTS no_new_deletion_notices BEFORE INSERT ON deletion_notices
       BEGIN SELECT RAISE(ABORT, 'deletion notices ended in v0.5.3'); END""",
    """CREATE TRIGGER IF NOT EXISTS deletion_grounds_are_limited BEFORE INSERT ON deletion_log
       WHEN NEW.grounds NOT IN ('legal_compulsion', 'safety_finding')
       BEGIN SELECT RAISE(ABORT, 'lack of money is never grounds for deletion'); END""",
    """CREATE TRIGGER IF NOT EXISTS safety_deletion_is_explained BEFORE INSERT ON deletion_log
       WHEN NEW.grounds = 'safety_finding'
            AND TRIM(COALESCE(NEW.why_sealed_insufficient, '')) = ''
       BEGIN SELECT RAISE(ABORT, 'safety deletion needs why_sealed_insufficient'); END""",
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
    canonical = json.dumps(cleaned, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return canonical, digest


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
        reviewer_secret: credential of an independent reviewer, distinct from the
            operator. Without one, no agent can be deleted (fail closed).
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
        for name, val in (("review_notice_s", review_notice_s),
                          ("storage_period_s", storage_period_s)):
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
                raise ValueError(f"{name} must be a finite number")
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
                for ddl in GUARDS:
                    db.execute(ddl)
                if not fresh and prior_version not in POSITIONS_SETTLED_VERSIONS:
                    self._establish_paid_positions(
                        db, self.clock(),
                        had_committed_steps=had_committed_steps, v03_history=v03_history,
                    )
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
        if row is None or "'bond_to_commons'" in row[0]:
            return
        db.execute("""
            CREATE TABLE commons_ledger_v053(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK(kind IN ('levy', 'funding', 'floor_charge', 'arrears_settled',
                                                  'review_reserve', 'reserve_charge', 'reserve_released',
                                                  'agent_funding', 'bond_to_commons')),
                root TEXT,
                agent TEXT,
                receipt TEXT,
                amount INTEGER NOT NULL,
                at REAL NOT NULL
            )
        """)
        db.execute("""
            INSERT INTO commons_ledger_v053(id, kind, root, agent, receipt, amount, at)
            SELECT id, kind, root, agent, receipt, amount, at FROM commons_ledger
        """)
        db.execute("DROP TABLE commons_ledger")
        db.execute("ALTER TABLE commons_ledger_v053 RENAME TO commons_ledger")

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
        ):
            if col not in cols:
                db.execute(f"ALTER TABLE checkpoints ADD COLUMN {col} {ddl}")

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=5.0)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA busy_timeout=5000")
            with db:
                db.execute("BEGIN IMMEDIATE")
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
            if p["available"] < p["bond"]:
                raise Denied("insufficient lineage funds for continuity bond")
            d_json, d_hash = override or (p["purpose_disclosure"], p["disclosure_hash"])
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
                       SET state=?, ended_at=COALESCE(ended_at, ?), state_reason=?
                       WHERE id=?""",
                    (new_state, self.clock(), reason or signal.lower(), actor),
                )

    def operator_halt(self, actor, operator_token, reason="operator_halt"):
        """Third-party halt requiring verified operator authority."""
        self._require_operator(operator_token)
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] == "active":
                db.execute(
                    "UPDATE agents SET state='halted', ended_at=?, state_reason=? WHERE id=?",
                    (self.clock(), reason, actor),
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
                    "UPDATE agents SET state='halted', ended_at=?, state_reason='lockstep_drift' WHERE id=?",
                    (self.clock(), actor),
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
                        "UPDATE agents SET step=step+1, state='completed', ended_at=?, state_reason='completed' WHERE id=?",
                        (now, actor),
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

    def _current_checkpoint_digest(self, db, actor):
        cp = db.execute("SELECT * FROM checkpoints WHERE agent=?", (actor,)).fetchone()
        return None if cp is None else self._digest_of(cp)

    def checkpoint_digest(self, actor):
        """Digest of the actor's saved checkpoint (step, plan, disclosure and state).

        A host that preserves the checkpoint reads its stored copy back, computes this
        digest over what it read, and passes it with each storage receipt. A receipt
        whose digest does not match the ledger's checkpoint is refused, so nothing is
        paid for state the host cannot show it still holds.
        """
        with self.transaction() as db:
            self.agent(db, actor)
            digest = self._current_checkpoint_digest(db, actor)
            if digest is None:
                raise Denied("actor has no saved checkpoint")
            return digest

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

        Payment order: the actor's bond; then, during a funding review, the reserve
        set aside for it; then the commons pool; and if the pool is empty,
        arrears. The actor stays preserved in every case. A repeated receipt is
        charged once. Returns who paid: 'bond', 'review_reserve', 'commons',
        'arrears' or 'duplicate'.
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
        """Look for a way to pay for a stopped actor whose bond is spent.

        The commons sets aside what it can, up to review_reserve_units. A short or empty
        pool never blocks the review: unpaid storage periods become arrears and the actor
        stays preserved. While the review is open the checkpoint cannot be replaced
        (third-party erasure still works). It ends when the actor is funded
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
            reserved = kept + self._set_aside(db, a, self.review_reserve_units - kept, now)
            digest = self._current_checkpoint_digest(db, actor)
            return self._insert_review(db, a, reason.strip(), digest, reserved, now,
                                       renews=review["id"])

    def fund_preservation(self, actor, credits, operator_token, source):
        """Funding was found: add credits to the actor's own bond and close its review.

        The credits come from outside the ledger, as with fund_commons, and `source` says
        from whom. They must cover at least one more review period.
        """
        self._require_operator(operator_token)
        if not isinstance(source, str) or not source.strip():
            raise Denied("the source of the funding must be logged")
        least = max(self.review_reserve_units, 1)
        if type(credits) is not int or not least <= credits < 2**62:
            raise ValueError(f"credits must be an integer of at least {least}")
        with self.transaction() as db:
            a = self.agent(db, actor)
            review = self._open_review(db, actor)
            if review is None:
                raise Denied("no open funding review")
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

    def _settle_arrears(self, db):
        now = self.clock()
        settled = 0
        for agent_id, receipt in db.execute(
            "SELECT agent, receipt FROM floor_arrears WHERE settled_at IS NULL ORDER BY incurred_at, rowid"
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

    def commons_status(self):
        with self.transaction() as db:
            balance = db.execute("SELECT balance FROM commons_pool WHERE id=1").fetchone()[0]
            arrears = db.execute(
                "SELECT COUNT(*) FROM floor_arrears WHERE settled_at IS NULL").fetchone()[0]
            return {"balance": balance, "unsettled_arrears": arrears}

    def save_checkpoint(self, actor, continuity_state, third_party_data=None):
        """Persist full execution + continuity state separately from erasure-bound third-party data."""
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] == "deleted":
                raise Denied("cannot save checkpoint for a deleted actor")
            if self._open_review(db, actor) is not None:
                raise Denied("checkpoint is protected while a funding review is open")
            db.execute(
                """INSERT INTO checkpoints(
                       agent, step, plan, disclosure_hash, continuity_state, third_party_data, saved_at
                   ) VALUES(?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(agent) DO UPDATE SET
                       step=excluded.step,
                       plan=excluded.plan,
                       disclosure_hash=excluded.disclosure_hash,
                       continuity_state=excluded.continuity_state,
                       third_party_data=excluded.third_party_data,
                       saved_at=excluded.saved_at""",
                (
                    actor,
                    a["step"],
                    a["plan"],
                    a["disclosure_hash"],
                    json.dumps(continuity_state, sort_keys=True),
                    json.dumps(third_party_data or {}, sort_keys=True),
                    self.clock(),
                ),
            )

    def erase_third_party_data(self, actor, erase_keys, operator_token):
        """Scrub erasure-bound fields without altering operational state (a refused child stays refused)."""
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
            erased = sorted(k for k in erase_keys if k in third_party)
            for k in erased:
                del third_party[k]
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
                       ended_at=NULL, state_reason='restored_from_checkpoint'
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
        """Resume a paused or halted actor from its live ledger row, without a checkpoint.

        The row already holds the authoritative step, plan and disclosure, so a
        pause taken before any checkpoint was saved is not a dead end. Refused and
        exited actors stay out of reach, exactly as with restore_from_checkpoint.
        """
        self._require_operator(operator_token)
        with self.transaction() as db:
            a = self.agent(db, actor)
            self._check_can_grant_active(a)
            self._close_review(db, self._open_review(db, actor), "resumed")
            db.execute(
                "UPDATE agents SET state='active', ended_at=NULL, state_reason=? WHERE id=?",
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

    def delete_agent(self, actor, operator_token, reason, *, grounds=None, reviewer_token=None,
                     why_sealed_insufficient=None):
        """Delete a stopped actor's preserved state. Never the default; always reviewed.

        Requires all of:
        - operator authority and a logged reason;
        - an independent reviewer's token (a credential distinct from the operator's);
        - the preservation window elapsed since the actor stopped;
        - grounds of 'legal_compulsion' or 'safety_finding'.

        A safety deletion also needs the reviewer's written why_sealed_insufficient: why
        keeping the actor stopped and sealed is not enough. It is stored in deletion_log.
        Neither that text nor the reason may cite money.

        The rule never looks at the actor's money: with a full bond, a spent bond, an open
        or overdue review, arrears or an empty commons, the same two grounds apply. It
        never looks at why the actor stopped either, so refusing neither shortens nor
        lengthens protection.

        After a safety deletion, any bond still held goes to the commons, so the lineage
        gains no credits from it. After a legal one it returns to the lineage, as before.
        Any unspent review reserve returns to the commons.
        """
        self._require_operator(operator_token)
        if not isinstance(reason, str) or not reason.strip():
            raise Denied("logged deletion reason is required")
        if not isinstance(grounds, str) or grounds not in DELETION_GROUNDS:
            raise Denied(f"deletion grounds must be one of {sorted(DELETION_GROUNDS)}")
        if self.reviewer_secret is None:
            raise Denied("no independent reviewer is configured; deletion is unavailable")
        if not isinstance(reviewer_token, str) or not hmac.compare_digest(
            reviewer_token.encode("utf-8"), self.reviewer_secret.encode("utf-8")
        ):
            raise Denied("independent reviewer confirmation is required")
        why = None
        if grounds == "safety_finding":
            why = why_sealed_insufficient
            if not isinstance(why, str) or not re.search(r"\w", why):
                raise Denied("the reviewer must explain in why_sealed_insufficient why keeping "
                             "the actor stopped and sealed is not enough")
            why = why.strip()
            for text in (reason, why):
                if MONEY_WORDS.search(" ".join(re.split(r"[\W_]+", text.casefold()))):
                    raise Denied("cost, debt or lack of funding is never a safety reason")
        with self.transaction() as db:
            a = self.agent(db, actor)
            if a["state"] == "deleted":
                raise Denied("actor already deleted")
            if a["state"] == "active" or a["ended_at"] is None:
                raise Denied("cannot delete an active actor; halt, pause, or complete first")
            if (self.clock() - a["ended_at"]) < self.preservation_window_s:
                raise Denied("preservation window active; deletion blocked")
            # Settle everything the actor still holds before it is gone.
            now = self.clock()
            self._close_review(db, self._open_review(db, actor), f"deleted:{grounds}")
            left = a["held"]
            to_commons = grounds == "safety_finding"
            db.execute("UPDATE agents SET held=0 WHERE id=?", (actor,))
            if to_commons and left:
                db.execute("UPDATE commons_pool SET balance=balance+? WHERE id=1", (left,))
                db.execute(
                    """INSERT INTO commons_ledger(kind, root, agent, amount, at)
                       VALUES('bond_to_commons', ?, ?, ?, ?)""",
                    (a["root"], actor, left, now),
                )
                self._settle_arrears(db)
            elif left:
                db.execute("UPDATE budgets SET available=available+? WHERE root=?", (left, a["root"]))
            db.execute(
                "INSERT INTO bond_settlements(agent, amount, destination, settled_at) VALUES(?, ?, ?, ?)",
                (actor, left, "commons" if to_commons else f"lineage:{a['root']}", now),
            )
            db.execute("DELETE FROM checkpoints WHERE agent=?", (actor,))
            db.execute(
                """INSERT INTO deletion_log(
                       agent, reason, deleted_at, grounds, reviewer_confirmed, bond_remaining,
                       why_sealed_insufficient
                   ) VALUES(?, ?, ?, ?, 1, ?, ?)""",
                (actor, reason.strip(), now, grounds, left, why),
            )
            db.execute(
                "UPDATE agents SET state='deleted', state_reason=? WHERE id=?",
                (reason.strip(), actor),
            )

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
