"""Permanent Amendment 6 gate. Run python3 -B check_v0244.py from the extracted root."""
from pathlib import Path
import subprocess
import sys


def run(*args):
    result = subprocess.run([sys.executable, '-B', *args], cwd=Path(__file__).resolve().parent,
                            check=True, stdout=subprocess.PIPE, text=True)
    print(result.stdout, end='', flush=True)
    return result.stdout


def main():
    run('-m','unittest','-v','test_amendment6','test_v0242_scope','test_group_guard',
        'test_effective_limits','test_v0241_ruling','test_peer_cases','test_v0243_remainder',
        'test_v0244_partial_split')
    run('check_amendment6_mutations.py')
    run('check_r2_mutations.py')
    for seed, expected in [(2412,4297),(7,4252)]:
        report = run('eff_ceiling_props.py','.','5000',str(seed))
        if (f"{{'cases': {expected}}}" not in report or
                'cumulative use: 0;' not in report or 'first: None' not in report):
            raise SystemExit('Reviewer sweep failed or lost coverage')
    if "applied ['root/h0']" not in run('review_0241/case708.py','.'):
        raise SystemExit('Case 708 regression')
    for seed in (242,7,99):
        run('check_variable_limits.py','4000',str(seed))
    print('Amendment 6 checks passed')


if __name__ == '__main__':
    main()
