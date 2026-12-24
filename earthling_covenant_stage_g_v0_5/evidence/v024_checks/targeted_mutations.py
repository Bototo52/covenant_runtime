"""Run the edited anchors separately against the behavior each mutation targets."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from plant_bugs import BUGS, SRC

v24 = 'tests.stage_f_v024_checks.PhysicalLimits.test_'
shared = 'tests.test_stage_f_interactions.SharedLoss.test_'
targets = {
    64:v24+'two_physical_holds_add_within_one_order',
    67:v24+'overlapping_cost_is_checked_before_group_debit',
    202:'tests.stage_f_v018_checks.BranchAttribution.test_only_the_orders_drawing_more_are_referred',
    203:shared+'mixed_ceilings_include_ungrouped_peer',
    223:shared+'one_joint_ceiling_before_dropping_inner_orders',
    262:'tests.stage_f_v023_checks.RetainedCeiling.test_overdue_child_cannot_block_unrelated_root_cut',
    266:v24+'transfer_and_withholding_are_separate',
    267:v24+'transfer_and_withholding_are_separate',
    268:v24+'overlapping_cost_is_checked_before_group_debit',
}
for i, test in targets.items():
    name,mod,a,b = BUGS[i]
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)/'edited'
        shutil.copytree(SRC, root)
        src=root/'stage_f'/mod
        text=src.read_text()
        assert text.count(a)==1
        src.write_text(text.replace(a,b))
        result=subprocess.run([sys.executable,'-B','-m','unittest',test],cwd=root,
                              env=dict(os.environ,PYTHONPATH='.'),capture_output=True,text=True)
        ok=(result.returncode==1 and 'FAIL:' in result.stderr and 'ERROR:' not in result.stderr
            and 'AssertionError' in result.stderr)
        print(i, name, test,'assertion' if ok else 'CHECK',flush=True)
        if not ok:
            print(result.stderr)
            sys.exit(1)
