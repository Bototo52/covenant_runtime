"""Run python3 -B SG07_RC3_Clock_Order.py /path/to/extracted/package.
Proposed B3 rule: arm the alternate deadline on the first missed round
even after an elapsed-time transfer. Never extend it on a later tick.
Uses the A01 fixture in a fresh temporary store for every trace.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from tests.test_stage_g_sg07 import TestStageGSG07, StageGHost

CID = 'sg07_case:recognition:preservation:sub/alice:preservation'


def trace(tick, restart, recipients):
    t = TestStageGSG07()
    t.setUp()

    def reopen():
        return StageGHost.open(t._make_a01_tree, t.db, t.cp, t.ROSTER, recipients)

    host = reopen()
    try:
        t._register_a01(host)

        def settle(r, hour, sponsor=None):
            report = host.run_round(r, t._make_a01_inputs(alice_sponsor=sponsor),
                                    transaction_id=f'r{r}', as_of_ts=hour)
            case = host.independence_status()['cases'].get(CID)
            if r >= 3:
                return (case.status, case.alt_due_before_round, case.alt_deadline_ts,
                        report.nodes['sub'].awards['alice'].preservation)

        settle(1, 0)
        settle(2, 10, 'R_A1')
        if tick:
            host.advance_clock(58)
        if restart:
            host.close()
            host = reopen()
        return settle(3, 58), settle(4, 59)
    finally:
        host.close()
        t.tearDown()


failures = 0
for roster in [('EXT1','EXT2','EXT3'), ()]:
    expected = (('transferred_to_alternate' if roster else 'escalation_unroutable', 3, 82, 1),
                ('hard_stop_withheld', 3, 82, 0))
    for reboot in (False, True):
        for first in (False, True):
            actual = trace(first, reboot, roster)
            failures += actual != expected
            print('PASS' if actual == expected else 'FAIL', 'recipients', len(roster),
                  'restart', reboot, 'tick_first', first, actual)
print(f'{failures}/8 traces differ from proposed policy')
sys.exit(int(bool(failures)))
