"""Independent parent-stock arithmetic. No imports from the archive. Python 3.12."""
import sys,csv
from pathlib import Path
from fractions import Fraction as F
from itertools import product
Z,M,K=F(0),F(15,2),F(120)
policies=('uncoupled','fixed_6','fixed_4.5','floor_only','stage_e','reserve_last','stage_f_without_refill','stage_f')
def schedules():
    for t,q in product((1,3,6,8,10,11,12,14,20,30,100),(40,50,52,53,54,56,60,65,70)):
        yield {t:q}
    for t,q in product((8,10,12),(10,15,20,25,30)):
        yield {6:52,t:q}
    for gap,a,b in product((5,10,20,40,80,200),(44,52,60),(35,40,44,48)):
        yield {6:a,6+gap:b}
def growth(x):
    return min(3*x,x+60,180-x,360-3*x)/16
def cap(s,r):
    # Simultaneously solve the four linear inequalities G(s-h) >= h+r.
    return max(Z,min(M,s-20,(3*s-16*r)/19,(s+60-16*r)/17,(180-s-16*r)/15,(360-3*s-16*r)/13))
def quantities(policy,s,b,p):
    ordinary=min(M,max(Z,s-60))
    if policy=='uncoupled': ordinary=s
    if policy=='fixed_6': ordinary=min(s,F(6))
    if policy=='fixed_4.5': ordinary=min(s,F(9,2))
    if policy=='floor_only': ordinary=max(Z,s-20)
    draw=min(b,max(Z,p-ordinary))
    extra=Z
    if p>ordinary and policy in ('reserve_last','stage_f','stage_f_without_refill','fixed_rise','prior_basis'):
        if policy=='reserve_last' and p<=cap(s,Z): draw=Z
        rest=p-draw
        if rest>ordinary:
            if policy=='fixed_rise': extra=min(rest,cap(s,F(1)))
            elif rest<=cap(s,Z): extra=rest
            else: extra=cap(s,(rest if policy=='prior_basis' else min(rest,M))/4)
    j=min(F(1),16-b,max(Z,ordinary-p)) if policy in ('stage_f','fixed_rise','prior_basis') else Z
    pp=min(p,max(ordinary,extra)+draw)
    oo=min(F(4),max(Z,ordinary-j-pp))
    ww=min(F(4),max(Z,ordinary-j-pp-oo))
    return pp,oo,ww,draw,j
def simulate(pol,shocks,s=F(100),b=F(16),p=F(4),rounds=600):
    paid=oper=surp=taken=Z
    worst,low,short,zero,back=p,s,0,None,None
    last=max(shocks,default=0)
    for t in range(1,rounds+1):
        u,o,w,d,j=quantities(pol,s,b,p)
        e=u+o+w-d+j
        x=s-e
        end=min(K,max(Z,x+growth(x)-shocks.get(t,0)))
        bn=b+j-d
        assert 0<=bn<=16 and 0<=x<=s and not (d and j)
        if pol.startswith('stage_') or pol in ('fixed_rise','reserve_last','prior_basis'):
            assert x>=min(s,F(20))
        mult=rounds-t+1 if t>last and (s,b)==(end,bn) else 1
        paid+=mult*u
        short+=mult*(u<p)
        oper+=mult*o
        surp+=mult*w
        taken+=mult*e
        worst=min(worst,u)
        low=min(low,x,end)
        if low==0 and zero is None: zero=t
        if t>last and end>=60 and back is None: back=t-last
        s,b=end,bn
        if mult>1: break
    return dict(opening_assets=F(116),unmet_preservation=rounds*p-paid,short_rounds=short,
          worst_round_preservation=worst,preservation=paid,operating=oper,surplus=surp,
          extraction=taken,minimum_stock=low,first_zero_round=zero,rounds_to_target=back,
          closing_stock=s,closing_reserve=b,agency_service=oper+surp)
def fmt(v): return f'{float(v):.9f}' if isinstance(v,F) else '' if v is None else str(v)
def main():
    source=Path(sys.argv[1])/'evidence'/'stage_f_counterfactual.csv'
    with source.open() as f: rows=list(csv.DictReader(f))
    refs={(r['arm'],r['losses_at_round']):r for r in rows}
    assert len(rows)==len(refs)==8*186
    lookup=[]
    for sh in schedules():
        label=' '.join(f'{q}@{t}' for t,q in sh.items())
        block={}
        for pol in policies:
            row=refs.pop((pol,label))
            obs=simulate(pol,sh)
            assert all(row[k]==fmt(v) for k,v in obs.items()),(pol,label,obs,row)
            block[pol]=obs
        block['fixed_rise']=simulate('fixed_rise',sh)
        lookup.append(block)
    assert not refs
    print('Validated 1488 rows, 14 numeric or event fields per row at published precision. Independently generated schedules.')
    for pol in (*policies,'fixed_rise'):
        rs=[r[pol] for r in lookup]
        mean=lambda k: float(sum(z[k] for z in rs)/len(rs))
        print(pol,'zero',sum(z['first_zero_round']!=None for z in rs),'gap',sum(z['short_rounds']>0 for z in rs),
              'below',sum(z['minimum_stock']<20 for z in rs),'mean preservation %.4f mean agency proxy %.4f'%(mean('preservation'),mean('agency_service')))
    for comp in ('stage_e','fixed_rise'):
        diffs=[r['stage_f']['unmet_preservation']-r[comp]['unmet_preservation'] for r in lookup]
        print('Stage F lower/equal/higher gap vs',comp,sum(v<0 for v in diffs),sum(v==0 for v in diffs),sum(v>0 for v in diffs))
    for p in (F(7,2),F(75,19),F(4),M,F(20)):
        for pol in ['stage_f','fixed_rise']+(['prior_basis'] if p==20 else []):
            path=simulate(pol,{},F(25),Z,p,60)
            print('S=25, P=',p,pol,'round 1',quantities(pol,F(25),Z,p)[0],'return to 60',path['rounds_to_target'],
                  '60-round gap %.4f'%float(path['unmet_preservation']))
    for pol in ('stage_f','fixed_rise'):
        print('S=76/3, P=4',pol,'first',quantities(pol,F(76,3),Z,F(4))[0],'return to 60',simulate(pol,{},F(76,3),Z,F(4))['rounds_to_target'])
if __name__=='__main__': main()
