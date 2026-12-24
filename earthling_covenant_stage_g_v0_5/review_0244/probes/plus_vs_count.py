"""Does the additive reading of 6.1 ever disagree with the solver on zero vs positive?
Single holon. a, b verified; c, d unconfirmed. Auto gives a and c one unit each.
The order moves a's and c's units to b and d. Verified total is unchanged, but a
verified donor (a) gives part of its unit to an unconfirmed recipient (d)."""
import sys
from fractions import Fraction as F
sys.path.insert(0, sys.argv[1])
from test_v0241_ruling import settle

a, b, c, d = [('root', k) for k in 'abcd']
solver, result = settle({'root': ('root',)}, {a: F(1), b: F(0), c: F(1), d: F(0)},
                        {'root': {a: F(0), b: F(1), c: F(0), d: F(1)}}, {'root': F(3)}, unconfirmed={c, d})
print('applied', sorted(result.applied), 'aside', dict(result.aside))
use = result.uses.get('root')
print('use', use)
print('solo debit recorded', solver._solo_debit.get(('root', 'L'), 0))
print('moves', [(m.donor[1], m.recipient[1], str(m.amount)) for m in result.transfers])
verified = {a, b}
disp = sum((m.amount for m in result.transfers if m.donor in verified and m.recipient not in verified), F(0))
print('verified-to-unconfirmed transfer in solver record', disp)
print('additive reading of 6.1: withheld 0 + displaced', disp, '=', disp, '-> positive' if disp else '-> zero')
print('Gate v1.3 s.1 count (what the solver records):', solver._solo_debit.get(('root', 'L'), 0), '-> solo-zero')
