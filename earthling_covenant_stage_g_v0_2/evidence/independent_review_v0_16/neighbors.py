"""Sibling isolation. Rename only the holon holding an exception, keeping the other holon B fixed."""
from fractions import Fraction as F
from tests.stage_f_fixtures import family, commons, person, with_shock, backed, got, PANEL, VOTES, FRESH_VOTES
from tests.test_gate_v13_loss_register import exc
from stage_f.holon import CaseKind


def compare(holder='A', seq='HB', mode='both', root_cap=F(3,2), cut=F(1,4), bid=F(3,4)):
    people = {holder: (person('holder',2,0,0),), 'B': (person('receiver',2,0,0),)}
    t,x = family(commons(20+root_cap), people, {n:commons(21) for n in people})
    share = root_cap/2
    data = with_shock(x,'root',root_cap-F(15,4))
    for n in people:
        data = with_shock(data,n,share-(21-share)*F(3,16))
    opening = t.run_round(1,data)
    assert got(opening,holder,'B') == (share,share)
    exception = backed(t,exc(5,'winter','L'),holder)
    for branch in seq:
        h = branch=='H'
        if mode!='both' and mode!=('hold' if h else 'other'):
            continue
        n = holder if h else 'B'
        case = next(c for c in opening.nodes[n].open_cases if c.kind==CaseKind.TEMPORARY_SHORTAGE)
        amounts = {(holder,'holder'):share-cut} if h else {('B','receiver'):bid}
        t.issue_panel_order('hold' if h else 'ordinary',case.case_id,amounts,'preservation',
                            VOTES if h else FRESH_VOTES,PANEL,2,2,exception if h else None)
    report = t.run_round(2,x)
    assert t.run_round(2,x) is report and not t.problems(t.checkpoint())
    assert all(report.nodes[n].flow.step.conservation_holds() for n in (holder,'B','root'))
    assert report.nodes['root'].flow.step.opening_stock == 20+root_cap
    assert all(report.nodes[n].flow.step.opening_stock == 21 for n in people)
    return (got(report,holder,'B'), report.nodes['root'].flow.step.extraction,
            t.loss_usage('L'), report.nodes[holder].kept_back,
            tuple(report.nodes[n].panel_order_applied for n in (holder,'B')))


if __name__=='__main__':
    for mode in ('none','hold','other','both'):
        for n in 'AZ':
            for seq in ('HB','BH'):
                print(mode,n,seq,compare(n,seq,mode))
