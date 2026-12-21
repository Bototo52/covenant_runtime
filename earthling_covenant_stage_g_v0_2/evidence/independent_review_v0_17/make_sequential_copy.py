"""Copy a v0.17 release and restore the sequential sibling loop it replaced, for comparison only.

v0.16 settled each top subtree against awards already updated by the subtrees before it. This copy does the same,
so the matched grid can be run on both versions. It is not a proposed fix.

Usage: python3 -I make_sequential_copy.py <v0.17 release folder> <new folder>
"""
from pathlib import Path
import shutil
import sys

V017 = '''            subtree_results: List[Dict[EntityKey, Fraction]] = []
            for top in (n for n in left if not any(a in left for a in self.ancestors[n][1:])):
                members = [n for n in left if top in self.ancestors[n]]
                problems, result, mine = self._together(members, left, self.auto, self.loss_so_far)
                dropped.update(problems)
                if not problems:
                    subtree_results.append(result)
                    uses.update(mine)
            for result in subtree_results:
                paid.update(result)'''

SEQUENTIAL = '''            for top in (n for n in left if not any(a in left for a in self.ancestors[n][1:])):
                members = [n for n in left if top in self.ancestors[n]]
                problems, result, mine = self._together(members, left, paid, self.loss_so_far)
                dropped.update(problems)
                if not problems:
                    paid.update(result)
                    uses.update(mine)'''

if __name__ == '__main__':
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns('__pycache__'))
    target = dst / 'stage_f' / 'orders.py'
    text = target.read_text()
    if text.count(V017) != 1:
        sys.exit('the v0.17 sibling loop was not found exactly once')
    target.write_text(text.replace(V017, SEQUENTIAL))
    print(f'wrote {dst} with the sequential sibling loop')
