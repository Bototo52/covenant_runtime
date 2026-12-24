"""Three tiers with a common loss. Check the root against a direct inequality."""
from collections import Counter
from fractions import Fraction as F
from itertools import permutations,product
from types import SimpleNamespace

from stage_f.coupling import preservation_fill
from stage_f.orders import Orders, Standing

A, B = ('A','a'), ('B','b')
PATH = {'A':('A','child','mid','root'), 'B':('B','mid','root'),
        'child':('child','mid','root'), 'mid':('mid','root'), 'root':('root',)}
INSIDE = {'child':[A], 'mid':[A,B], 'root':[A,B]}
AUTO = {A:F(1),B:F(1)}


def divide(asks,spent,kept):
    return preservation_fill(asks,(),[(list(asks), F(2)-sum(spent.values())-sum(kept.values()))])


def hold(n, amounts):
    order = SimpleNamespace(order_id=n,exception=True,loss_id='L')
    return Standing(order, amounts, amounts)


def check():
    counts = Counter()
    for prior, ceiling, amount, cut, target in product(
            [F(0), F(1,8)], [F(1,2), F(5,8), F(3,4), F(1), F(2)],
            [F(1,2),F(5,8),F(3,4)], [F(1,4),F(1,2),F(5,8),F(3,4),F(1)], [A,B]):
        # The child and middle instructions both reach the threshold on A.
        # B can inherit only the middle panel's own exhausted ceiling.
        limits = {'child':F(1,2), 'mid':ceiling, 'root':F(3)}
        expected = {('L',A):F(1,2)}
        if prior+amount >= ceiling:
            expected['L',B] = ceiling
        eligible = prior+cut < expected.get(('L',target), F(3))
        requested = dict(AUTO)
        requested[target] -= cut
        orders = {'child':hold('child',{A:F(1,2)}),
                  'mid':hold('mid',{A:1-amount/2,B:1-amount/2}),
                  'root':hold('root',requested)}
        for sequence in permutations(orders):
            solver = Orders(PATH,INSIDE,AUTO,(),AUTO,divide,{'L':prior},limits,lambda *_:F(1))
            result = solver.settle({k:orders[k] for k in sequence},{})
            context = prior,ceiling,amount,cut,target,sequence
            assert solver.protections == expected, (context,solver.protections,expected)
            assert result.applied == ({'root':'root'} if eligible else {}), context
            assert result.paid == (requested if eligible else AUTO), context
            assert solver.replay(()).paid == AUTO, context
            assert solver.replay(('root',)).paid == result.paid, context
            assert solver.protections == expected, context
            counts['applied' if eligible else 'referred'] += 1
    print(sum(counts.values()),'settlements,',counts['applied'],'root orders applied,',
          counts['referred'],'referred, zero mismatches')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('enable assertions')
    check()
