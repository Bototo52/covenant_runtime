"""Run the edited anchors separately against the behavior each mutation targets."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from plant_bugs import BUGS, SRC

targets = {203:'tests.test_stage_f_interactions.SharedLoss.test_mixed_ceilings_include_ungrouped_peer'}
for i, method in enumerate(['transferred_donor_has_no_retained_ceiling','overdue_child_cannot_block_unrelated_root_cut',
                            'retry_drops_inner_ceiling_after_joint_referral','verified_displacement_without_idle_still_protected',
                            'lower_ceiling_does_not_spread_through_a_mixed_order'],261):
    targets[i]='tests.stage_f_v023_checks.RetainedCeiling.test_'+method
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
