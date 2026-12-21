"""Run live two-loss fixtures in isolated interpreters. Require assertion failures."""
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
group = ('] or group\n',']\n')
line = 'active_rest = [] if split else [(n, use) for n, use in active if n not in split]'
narrow = (line,'active_rest = [(n, use) for n, use in active if n not in split]')
restore = (line,'active_rest = [(n, use) for n, use in active if n not in split] or rest')
limit = ('min(self._limit(n, use) for n, use in rest)', 'min(self._limit(n, use) for n, use in active_rest)')
prior = 'test_amendment6.Amendment6.test_'
new = 'test_v0243_remainder.RemainderWaits.test_C11_'
partial = 'test_v0244_partial_split.PartialSplitWaits.test_P_'
checks = [('active_rest as limit',[limit],[prior+'C5',prior+'C9']),
          ('omit group fallback',[group],[prior+'C4',prior+'C4b']),
          ('restore same-pass referral',[restore],[prior+'C10',new+'remainder_waits_for_resettlement',
                                                   new+'first_decision_refers_only_the_disagreement',
                                                   partial+'survivors_wait_for_resettlement',
                                                   partial+'first_decision_refers_only_the_disagreement']),
          ('defer only when every eligible order splits',[narrow],
           [partial+'survivors_wait_for_resettlement',partial+'first_decision_refers_only_the_disagreement'])]
driver = """
import stage_f.orders as module
from pathlib import Path
import unittest
source = Path(module.__file__).read_text()
for old,new in edits:
    assert source.count(old)==1, old
    source = source.replace(old,new)
exec(compile(source,module.__file__,'exec'),vars(module))
suite = unittest.defaultTestLoader.loadTestsFromNames(cases)
result = unittest.TestResult()
suite.run(result)
assert result.testsRun==len(cases) and len(result.failures)==len(cases) and not result.errors, (result.errors,result.failures)
"""
for label,edits,cases in checks:
    subprocess.run([sys.executable,'-B','-c',f'{edits=};{cases=};'+driver],cwd=root,check=True)
    print(label, 'detected by', *cases)
