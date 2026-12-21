"""Run a script from this kit against an older release, borrowing v0.19's test fixture file.

probe_operating.py and test_v019_review.py import tests/stage_f_v019_checks.py, which v0.18 does not have.
This loads that one file from the v0.19 release by path and then runs the script. Nothing else is borrowed.

Usage (from the v0.18 release root):
    PYTHONPATH=.:<kit> python3 -B <kit>/with_v019_fixture.py <v0.19 release root> <kit script>
"""
import importlib.util
import runpy
import sys
from pathlib import Path

v019, script = Path(sys.argv[1]), sys.argv[2]
spec = importlib.util.spec_from_file_location("tests.stage_f_v019_checks", v019 / "tests" / "stage_f_v019_checks.py")
module = importlib.util.module_from_spec(spec)
sys.modules["tests.stage_f_v019_checks"] = module
spec.loader.exec_module(module)
sys.argv = [script, "-v"] if script.endswith("test_v019_review.py") else [script]
runpy.run_path(script, run_name="__main__")
