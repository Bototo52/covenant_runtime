"""Probe F over partial transfers. Run from a release root with PYTHONPATH=."""
from collections import Counter
from fractions import Fraction as F
from itertools import permutations,product
from types import SimpleNamespace
from stage_f.coupling import preservation_fill
from stage_f.orders import Orders, Standing

A,B,C,X,Y = ('unit','a'),('unit','b'),('mid','c'),('sib','x'),('sib','y')
PATH = {'unit':('unit','child','mid','root'), 'child':('child','mid','root'),
        'mid':('mid','root'), 'sib':('sib','root'), 'root':('root',)}
INSIDE = {'child':[A,B],'mid':[A,B,C],'sib':[X,Y]}
AUTO = {k:F(1) for k in (A,B,C,X,Y)}
NEED = {k:F(2) for k in AUTO}


def divide(asks, spent, kept):
    room = F(5)-sum(spent.values())-sum(kept.values())
    return preservation_fill(asks,(),[(list(asks),room)])


def request(n, amounts):
    order = SimpleNamespace(order_id=n,exception=True if n!='sib' else None, loss_id='L')
    return Standing(order,amounts,amounts)


def main():
    counts, misses = Counter(),Counter()
    for prior, move, held_c, high in product([F(0),F(1,8)], [F(0),F(1,4),F(1,2)],
            [F(1,8),F(1,4),F(1,2),F(3,4),F(1)], [F(1),F(2)]):
        # Half a unit leaves A. A and B share a lower jurisdiction.
        # The transfer consumes part (or all) of that half before C is considered.
        held_a = F(1,2)-move
        limit = F(1,2) if held_a else high
        allowed = prior+held_a+held_c < limit
        caps = {'child':F(1,2),'mid':high}
        asks = {A:F(1,2), B:F(1)+move, C:F(1)-held_c}
        orders = {'child':request('child',{A:F(1,2),B:F(1)}),
                  'mid':request('mid',asks),
                  'sib':request('sib',{X:F(1,2),Y:F(3,2)})}
        for order in permutations(orders):
            solver=Orders(PATH,INSIDE,NEED,(),AUTO,divide,{'L':prior},caps,lambda *_:F(2))
            settled=solver.settle({n:orders[n] for n in order},{})
            want = {'mid','sib'} if allowed else {'sib'}
            checks={'solo':set(solver.admissible)==want, 'joint':set(settled.applied)==want,
                    'full replay':solver.replay(want).paid==settled.paid,
                    'middle replay':set(solver.replay({'mid'}).applied)==want-{'sib'},
                    'sibling':settled.paid[X]==F(1,2) and settled.paid[Y]==F(3,2)}
            if allowed:
                u=settled.uses.get('mid')
                checks['physical']=(u is not None and u.counted==held_a+held_c
                                    and dict(u.affected).get(A,F(0))==held_a
                                    and dict(u.affected).get(C,F(0))==held_c
                                    and sum(t.amount for t in settled.transfers if t.donor==A)==move)
            else:
                checks['automatic']=all(settled.paid[k]==AUTO[k] for k in (A,B,C))
            counts['allowed' if allowed else 'referred']+=1
            if not all(checks.values()):
                counts['failed']+=1
                misses.update(k for k,v in checks.items() if not v)
    print('settlements',counts['allowed']+counts['referred'],'expected applied',counts['allowed'],
          'expected referred',counts['referred'],'mismatching settlements',counts['failed'],'failed checks',dict(misses))
    return bool(counts['failed'])


if __name__=='__main__':
    raise SystemExit(main())
