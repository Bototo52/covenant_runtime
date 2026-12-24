import re,sys,hashlib,zipfile,stat
from pathlib import Path,PurePosixPath
def read(f):
    print(Path(f).name,hashlib.sha256(Path(f).read_bytes()).hexdigest())
    with zipfile.ZipFile(f) as z:
        assert z.testzip() is None
        files=[i for i in z.infolist() if not i.is_dir()]
        print('files',len(files),'CRC OK','archive comment',len(z.comment),'extra fields',sum(bool(i.extra) for i in files),'member comments',sum(bool(i.comment) for i in files),'timestamp range',min(i.date_time for i in files),max(i.date_time for i in files))
        assert len(set(i.filename.casefold() for i in files))==len(files)
        assert all(not PurePosixPath(i.filename).is_absolute() and '..' not in PurePosixPath(i.filename).parts and not stat.S_ISLNK(i.external_attr>>16) for i in files)
        root={i.filename.split('/')[0] for i in files}
        return {i.filename.split('/',1)[-1] if len(root)==1 else i.filename:z.read(i) for i in files}
old,new=map(read,sys.argv[1:])
diff=[k for k in new if old.get(k)!=new[k]]
print('changed or added',len(diff),'removed',sorted(set(old)-set(new)))
print(*sorted(diff),sep='\n')
for name,pattern in [('email',rb'[\w.+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'),('local paths',rb'(?i)(?:/Users/|/home/|/workspace/|/mnt/data/|[a-z]:\\Users\\)'),('private key',rb'-----BEGIN [A-Z ]*PRIVATE KEY-----')]:
    paths=[k for k in new if re.search(pattern,new[k])]
    print(name,'total matching files',len(paths),'changed matches', [k for k in paths if k in diff])
print('artifacts',[k for k in new if re.search(r'(^|/)(\.git/|\.env$|__pycache__/|\.DS_Store$|__MACOSX/)|\.(pyc|sqlite3?|db)$',k)])
