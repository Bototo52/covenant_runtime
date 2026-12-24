"""Usage from an extracted, unedited candidate root. Optional ZIP arguments are v0.16 then Stage E v0.3."""
from hashlib import sha256
from pathlib import Path
import sys,zipfile

def verify(path,stage_e=False):
    names=set()
    for line in path.read_text().splitlines():
        h,n=line.split(None,1)
        if stage_e and n=='README.md': n='README_STAGE_E.md'
        p=Path(n) if stage_e else path.parent/n
        assert p not in names and p.is_file() and sha256(p.read_bytes()).hexdigest()==h,p
        names.add(p)
    print(path,len(names),'OK')
    return names
manifest=Path('SHA256SUMS.txt')
files=verify(manifest)
assert files|{manifest}=={p for p in Path('.').rglob('*') if p.is_file()}
for m in sorted(Path('evidence').rglob('SHA256SUMS*.txt')):verify(m)
kernel=verify(Path('evidence/stage_e_v0_3_SHA256SUMS.txt'),True)
if len(sys.argv)>1:
    with zipfile.ZipFile(sys.argv[1]) as z:
        for p in sorted(Path('.').glob('Stage_F_Gate_v1*.md')):
            if 'Amendment_4' in p.name:continue
            entry,=[q for q in z.namelist() if q.endswith('/'+p.name)]
            print('v0.16 comparison',p,z.read(entry)==p.read_bytes())
if len(sys.argv)>2:
    with zipfile.ZipFile(sys.argv[2]) as z:
        for p in kernel:
            n='README.md' if p.name=='README_STAGE_E.md' else str(p)
            entry,=[q for q in z.namelist() if q.split('/',1)[-1]==n]
            assert z.read(entry)==p.read_bytes(), p
        print('Stage E v0.3 ZIP comparison',len(kernel),'OK')
