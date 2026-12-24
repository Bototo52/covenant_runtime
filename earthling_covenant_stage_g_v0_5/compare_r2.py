"""Run with paths to the extracted v0.24 and v0.23 roots."""
import os,sys,random,subprocess,json
from pathlib import Path
def sample(path):
    return json.loads(subprocess.check_output([sys.executable,'-B',__file__,'--sample',path]))
if sys.argv[1]=='--sample':
    sys.path.insert(0,sys.argv[2])
    import solver_properties as p
    rows=[]
    for seed in (2412,7,99):
        rng=random.Random(seed)
        for i in range(4000):
            c=p.build(rng)
            s,r=p.solve(c)
            if os.getenv("PROPERTY_STREAM"): p.relabel(c,rng)
            rows.append([sorted(r.applied),sorted((list(k),str(v)) for k,v in r.paid.items()),dict(r.aside),
                         {n:str(u.counted) for n,u in r.uses.items()},[n for n in s.admissible if not getattr(s,'_solo_debit',{}).get((n,c.proposals[n][1]))]])
    print(json.dumps(rows))
else:
    new=sample(str(Path(__file__).resolve().parent))
    base,old=map(sample,sys.argv[1:])
    six=[]
    for j,(a,b,o) in enumerate(zip(new,base,old,strict=True)):
        if a[:4]==b[:4]: continue
        extra=set(a[0])-set(b[0])
        print((2412,7,99)[j//4000],j%4000,sorted(extra),a[:2]==o[:2],flush=True)
        assert extra and extra<=set(a[4]) and set(b[0])<=set(a[0])
        assert all('combined debits' in b[2][n] for n in extra)
        if j<4000:
            six.append(j)
            assert a[:2]==o[:2]
    if not os.getenv("PROPERTY_STREAM"): assert six==[221,480,1019,1416,1502,3089]
    print('PASS',len(new))
