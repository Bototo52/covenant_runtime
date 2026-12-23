"""Independent checks of supersession, new stakes and review timing using fixed, equal ordinary shares."""
import csv
from itertools import product
from collections import Counter
from pathlib import Path
import sys
from probe import (F, world,order,votes,settle,active,Kind,ROSTER,replace,PanelVote,
                   commons,family,person,with_shock,got,exc,register,EXC,registrar)
H=F(1,2)
def supersession(reason,day,stop,b,reviewed):
    tree,x,c=world()
    order(tree,c,'old',last=10,terms={('A','a'):1-b,('B','b'):b})
    order(tree,c,'new',last=stop,people='ST',terms={('A','a'):F(3,5),('B','b'):F(2,5)})
    for r in range(2,stop+2):
        if reviewed:
            for case,_ in active(tree,Kind.REALLOCATION_CUT):
                tree.complete_review(case.case_id,'independent review',votes('QR'),ROSTER)
        data=x
        if reason=='withdrawn' and r==day:
            tree.withdraw_order('new','withdrawal',votes('ST'),ROSTER)
        if reason=='lapsed' and r==day:
            data={**x,'B':replace(x['B'],sponsors={'b':'S'})}
        value,used=settle(tree,data,r)
        if day<=r<=stop:
            assert used is None and F(value)==H
    return str(H),value
def current(stake,role,actor,after):
    tree,x=family(commons(100),{n:(person(n.lower(),2,0,0),) for n in 'AB'},{n:commons(21) for n in 'AB'})
    def step(r):
        data={**x,stake:replace(x[stake],sponsors={stake.lower():actor})} if r==(3 if after else 2) else x
        rep=tree.run_round(r,with_shock(with_shock(data,'A',F(-11,4)),'B',F(-11,4)))
        assert got(rep,'A','B')==(1,1)
        return rep
    first=step(1)
    cap=F(2,5)
    tree.register_loss('loss',cap,'units','loss',('d1',),2,'A','lab',True,votes('UV'),ROSTER,last_round=8)
    order(tree,first.nodes['B'].open_cases[0].case_id,'o',last=2,terms={('B','b'):F(3,5)},exception=exc(cap,'d1','loss'))
    assert 'ceiling' in step(2).nodes['B'].panel_order_set_aside
    step(3)
    case=active(tree,Kind.ORDER_SET_ASIDE)[0][0]
    panel={'yes':votes('SQ'),'dissent':votes('QR')+(PanelVote('S',False),),
           'alternate':votes('QR')+(PanelVote('K',False,True,'S',False),)}[role]
    try:
        tree.complete_review(case.case_id,'decision',panel,ROSTER)
        outcome='closed'
    except PermissionError:
        outcome='refused'
    return ('refused' if actor=='S' else 'closed'),outcome

def timing(length,review_mask):
    # Independent one-order clock. When a review arrives, it covers all outstanding events.
    tree,x,c=world()
    order(tree,c,'ordinary',last=length+1)
    pending=False
    expected=actual=''
    for r in range(2,length+2):
        if (review_mask>>(r-2))&1:
            for case,_ in active(tree,Kind.REALLOCATION_CUT):
                tree.complete_review(case.case_id,'checked',votes('QR'),ROSTER)
            pending=False
        expected+='0' if pending else '1'
        pending=True
        actual+=str(int(settle(tree,x,r)[0]=='1/10'))
    return expected,actual
def exception_clock(mask):
    tree,x,c=world()
    register(tree)
    order(tree,c,'exception',last=7,terms=EXC,exception=exc(5,'d1','loss'))
    first=None
    expected=actual=''
    for r in range(2,8):
        if mask & (1<<(r-2)):
            for case,_ in active(tree,Kind.WITHHELD):
                tree.complete_review(case.case_id,'checked',votes('QR'),ROSTER)
            first=None
        if first is None:
            first=r
        allow=r<=first+1
        expected+='1' if allow else '0'
        actual+=str(int(settle(tree,x,r,allow)[0]=='1/10'))
        assert tree.loss_usage('loss')==F(2,5)*actual.count('1')
    return expected,actual

def main():
    rows=[]
    for reason,day,stop,b,rev in product(['withdrawn','lapsed'],[3,4],[4,5,6],[F(1,10),F(1,5),F(3,10)],[False,True]):
        params=reason,day,stop,b,rev
        rows.append([reason,repr(params),*supersession(*params)])
    for stakeholder,role,actor,after in product('AB',['yes','dissent','alternate'],'ST',[False,True]):
        params=stakeholder,role,actor,after
        rows.append(['referral',repr(params),*current(*params)])
    for mask in range(32):
        rows.append(['ordinary clock',str(mask<<1),*timing(6,mask<<1)])
        rows.append(['exception clock',str(mask<<1),*exception_clock(mask<<1)])
    with Path(sys.argv[1]).open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow(['scenario','inputs','expected','observed'])
        w.writerows(rows)
    print('Counts by scenario and match',Counter((kind,a==b) for kind,_,a,b in rows))
if __name__=='__main__':main()
