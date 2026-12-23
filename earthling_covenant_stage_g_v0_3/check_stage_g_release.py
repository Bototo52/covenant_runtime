"""Verify a Stage G v0.3 release tree against its Stage G manifest and certified Stage F v0.25 baseline."""
from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
STAGE_F_V25_SIZE = 2187455
STAGE_F_V25_SHA256 = "a0fc2fa7433c3fcc02a36b56fdc5f7e58fa7da110d1f69b555084859c1f719f9"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def verify_manifest(path: Path) -> set[Path]:
    names: set[Path] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        expected_hash, rel = line.split(None, 1)
        target = path.parent / rel
        require(target.resolve().is_relative_to(ROOT) and target not in names and target.is_file(),
                f"Invalid manifest entry: {rel}")
        require(sha256(target.read_bytes()).hexdigest() == expected_hash,
                f"Digest mismatch for {rel}")
        names.add(target)
    print(f"{path.relative_to(ROOT)} {len(names)} OK")
    return names


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage_f_v025_zip", nargs="?", type=Path,
                        help="Optional path to certified Stage_F_v025.zip")
    base_zip = parser.parse_args().stage_f_v025_zip

    require(not any(p.suffix in {".pyc", ".pyo"} or p.name == "__pycache__" for p in ROOT.rglob("*")),
            "unexpected Python bytecode present")

    f_master = ROOT / "SHA256SUMS.txt"
    g_master = ROOT / "SHA256SUMS_stage_g.txt"
    f_files = verify_manifest(f_master)
    g_files = verify_manifest(g_master)
    require(f_files.isdisjoint(g_files), "Stage G manifest overlaps frozen Stage F v0.25 files")

    actual_all = {p for p in ROOT.rglob("*") if p.is_file()}
    expected_all = f_files | g_files | {f_master, g_master}
    if actual_all != expected_all:
        extra = sorted(str(p.relative_to(ROOT)) for p in actual_all - expected_all)
        missing = sorted(str(p.relative_to(ROOT)) for p in expected_all - actual_all)
        raise SystemExit(f"Inventory mismatch: extra={extra}, missing={missing}")

    if base_zip is not None:
        require(
            base_zip.stat().st_size == STAGE_F_V25_SIZE
            and sha256(base_zip.read_bytes()).hexdigest() == STAGE_F_V25_SHA256,
            "supplied baseline is not the verified Stage F v0.25 archive",
        )
        with ZipFile(base_zip) as zf:
            prefix = "earthling_covenant_stage_f_v0_25/"
            for p in sorted(f_files | {f_master}):
                rel = p.relative_to(ROOT).as_posix()
                require(zf.read(prefix + rel) == p.read_bytes(), f"frozen Stage F v0.25 file changed: {rel}")
        print(f"Frozen Stage F v0.25 baseline {len(f_files) + 1} files byte-identical OK")

    # Run the 6 peer ceiling cases from test_peer_cases.py against the solver in this tree
    sys.path.insert(0, str(ROOT))
    import test_peer_cases
    suite = unittest.defaultTestLoader.loadTestsFromModule(test_peer_cases)
    res = unittest.TextTestRunner(verbosity=0).run(suite)
    require(res.wasSuccessful() and res.testsRun == 6, "Stage F peer cases failed")
    print("Stage F peer cases 6/6 OK")
    print("Stage G v0.3 release checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
