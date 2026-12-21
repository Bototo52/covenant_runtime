"""Compare siblings that can rely on different effective ceilings for the same registered loss."""
from fractions import Fraction as F
from stage_b.verification import PanelVote
from stage_f.holon import CaseKind
from tests.stage_f_fixtures import family, commons, person, with_shock, got
from tests.test_gate_v13_loss_register import exc

def sibling(raisers='A', order='AB', low=F(7,10), high=F(6,5), directions='AB', cost=F(1,5)):
    """An ordinary unit each, a common debit of 2*cost after round two."""
    t,x=family(commons(100),{n:(person(n.lower(),2,0,0),) for n in 'AB'},
               {n:commons(21) for n in 'AB'})
    def settle(r,used):
        after=21-used
        shock=used-after*F(3,16)
        data=with_shock(with_shock(x,'A',shock),'B',shock)
        result=t.run_round(r,data)
        assert t.run_round(r,data) is result and not t.problems(t.checkpoint())
        assert all(result.nodes[n].flow.step.opening_stock==21 for n in 'AB')
        return result
    start=settle(1,F(1))
    assert got(start,'A','B')==(1,1)
    def votes(names):return tuple(PanelVote(n,True) for n in names)
    roster=frozenset('MNOPQRSTUVWX')
    t.register_loss('L',low,'units','winter',('doc',),2,'root','lab',True,votes('UV'),roster,last_round=4)
    # File the amendment first. A panel's own future rise cannot expand its order.
    members={'A':'MN','B':'OP','both':'MO','neither':'ST'}
    t.amend_loss_ceiling('L', high, 'revised estimate',votes(members[raisers]),roster,3)
    panels={'A':'MN','B':'OP'}
    for n in order:
        case=next(c for c in start.nodes[n].open_cases if c.kind==CaseKind.TEMPORARY_SHORTAGE)
        t.issue_panel_order('order-'+n,case.case_id,{(n,n.lower()):1-cost},'continuity',
                            votes(panels[n]),roster,2,3 if n in directions else 2,exc(low,'doc','L'))
    second=settle(2,1-cost)
    assert t.loss_usage('L')==2*cost
    third=settle(3,1-cost)
    return (got(second,'A','B'),got(third,'A','B'),t.loss_usage('L'),
            tuple(n for n in 'AB' if third.nodes[n].panel_order_set_aside),
            tuple(sorted(c.node_id for c,_ in t.review_queue() if c.kind==CaseKind.ORDER_SET_ASIDE)))

if __name__=='__main__':
    for names in ('A','B','both','neither'):
        for seq in ('AB','BA'):
            print(names,seq,sibling(names,seq))
