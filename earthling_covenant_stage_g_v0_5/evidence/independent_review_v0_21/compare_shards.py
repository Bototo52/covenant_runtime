"""Partition the shipped compare_with_v020 dump by seed. Run from a release root."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys, runpy, json

def shard(args):
    src, dest, start, stop = args
    dump = runpy.run_path(src)['dump']
    dump.__globals__['range'] = lambda n: range(start,stop)
    dump(dest,stop-start)
    return json.loads(Path(dest).read_text())

if __name__ == '__main__':
    _,checker,dest,workers=sys.argv
    import tempfile
    with tempfile.TemporaryDirectory() as tmp, ProcessPoolExecutor(int(workers)) as pool:
        tasks=[(checker,f'{tmp}/{i}',i,i+50) for i in range(0,3000,50)]
        result={}
        for chunk in pool.map(shard,tasks):
            result.update(chunk)
            if len(result)%500==0:print(len(result),'trees done',flush=True)
    assert set(map(int,result))==set(range(3000))
    Path(dest).write_text(json.dumps(result))
