"""Run each planted edit against a named regression in an isolated process."""
import subprocess,sys
from pathlib import Path

positive = 'self._solo_debit.get((n, loss), ZERO) > ZERO'
edits = [
    (positive,'True','ZeroDebitSpared'),
    (positive,positive+' or use.counted > ZERO','ZeroDebitSpared.test_case_1502_proportional_split_solo_zero_spared'),
    (positive,'use.counted > ZERO','StillReferredTogether.test_duplicate_hold_at_two_tiers_is_referred_with_the_group'),
    ('= use.counted\n','= ZERO if use.displaced else use.counted\n','StillReferredTogether.test_displacement_is_not_holding_back_nothing'),
    ('drop(final_over)\n                continue','drop(final_over)\n                applied_map = {n:v for n,v in applied_map.items() if n in left}','ZeroDebitSpared.test_recipient_cap_parent_spared_when_the_group_is_over')]
for before,after,name in edits:
    code = """
import stage_f.orders as module, unittest
from pathlib import Path
source = Path(module.__file__).read_text()
assert source.count(before)==1
exec(compile(source.replace(before,after), module.__file__, 'exec'),vars(module))
suite=unittest.defaultTestLoader.loadTestsFromName('test_v0241_ruling.'+name)
result=unittest.TestResult()
suite.run(result)
assert not result.errors and len(result.failures)==result.testsRun>0, (result.errors,result.failures)
print(name,result.testsRun,'assertion failures')
"""
    subprocess.run([sys.executable,'-B','-c',f'{before=};{after=};{name=};'+code],check=True,cwd=Path(__file__).parent)
