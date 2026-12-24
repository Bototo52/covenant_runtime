"""Standalone migration check for genuine v0.2, v0.3, or v0.4 stores -> native SG08.

Usage (from a fresh empty directory):
  python3 -B /path/to/migration.py /path/to/old_stage_g_root create
  python3 -B /path/to/migration.py /path/to/rc1_root upgrade
"""
from __future__ import annotations

from fractions import Fraction as F
from pathlib import Path
import sqlite3
import sys

mode = sys.argv[2]
target = Path(sys.argv[1]).resolve()

if mode == "create":
    sys.path.insert(0, str(target))
    from stage_b.models import EntityRoundInput
    from stage_f.coupling import HolonTree
    from stage_f.holon import Holon, NodeRoundInput
    from stage_g.host import StageGHost
    from tests.stage_f_fixtures import commons, recognize

    def mk():
        return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=10)))

    inp = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(1), F(0), ()),))}
    h = StageGHost.open(mk, Path("state.db"), Path("cp.json"), ("J1", "J2"), ("EXT1", "EXT2"))
    if (target / "stage_g" / "independence.py").is_file():
        from tests.stage_g_test_helpers import host_recognize
        host_recognize(h, inp)
    else:
        recognize(h.tree, inp)
        h.persist_recognition()
    rep = h.run_round(1, inp, transaction_id="r1")
    Path("before").write_text(h.tree.checkpoint().head_hash)
    print("created", rep.nodes["sub"].awards["alice"].preservation, "head", h.tree.checkpoint().head_hash)
    h.close()
elif mode == "upgrade":
    v4_root = target / "v04_base/earthling_covenant_stage_g_v0_4"
    sys.path.insert(0, str(v4_root if v4_root.exists() else target))
    sys.path.insert(0, str(target))
    from stage_b.models import EntityRoundInput
    from stage_f.coupling import HolonTree
    from stage_f.holon import Holon, NodeRoundInput
    from tests.stage_f_fixtures import commons
    from stage_g.host import StageGHost as SG08Host

    def mk():
        return HolonTree(Holon("root", (Holon("sub"),), commons(100, flow=10)))

    inp = {"sub": NodeRoundInput((EntityRoundInput("alice", "alice", F(1), F(0), ()),))}

    # Interrupted first open at before_publish leaves sg08_schema_version unset
    try:
        SG08Host.open(mk, Path("state.db"), Path("cp.json"), ("J1", "J2"), ("EXT1", "EXT2"),
                      migration_crash_hook=lambda pt: (_ for _ in ()).throw(InterruptedError(pt)) if pt == "before_publish" else None)
        raise AssertionError("expected InterruptedError")
    except InterruptedError:
        pass
    conn = sqlite3.connect("state.db")
    assert conn.execute("SELECT value FROM meta WHERE key='sg08_schema_version'").fetchone() is None
    conn.close()

    h1 = SG08Host.open(mk, Path("state.db"), Path("cp.json"), ("J1", "J2"), ("EXT1", "EXT2"))
    assert h1.verify_host() == []
    inits_1 = [e for e in h1.store.load_audit_chain() if e.kind == "sg08_schema_initialized"]
    assert len(inits_1) == 1
    head_1 = h1.tree.checkpoint().head_hash
    assert head_1 == Path("before").read_text()
    assert h1.run_round(1, inp, transaction_id="r1").nodes["sub"].awards["alice"].preservation==1
    h1.close()

    h2 = SG08Host.open(mk, Path("state.db"), Path("cp.json"), ("J1", "J2"), ("EXT1", "EXT2"))
    assert h2.verify_host() == []
    inits_2 = [e for e in h2.store.load_audit_chain() if e.kind == "sg08_schema_initialized"]
    assert len(inits_2) == 1 and h2.tree.checkpoint().head_hash == head_1
    r2 = h2.run_round(2, inp, transaction_id="r2", as_of_ts=1)
    assert r2.nodes["sub"].awards["alice"].preservation == 1 and not h2.verify_host()
    print("upgraded", h2.store.get_meta("sg08_schema_version"), "init_events", len(inits_2),
          "r2_award", r2.nodes["sub"].awards["alice"].preservation)
    h2.close()
else:
    raise SystemExit(f"unknown mode {mode!r}")
