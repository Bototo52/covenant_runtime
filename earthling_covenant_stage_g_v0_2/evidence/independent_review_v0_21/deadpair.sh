set -e
export PYTHONDONTWRITEBYTECODE=1
V21=$PWD
for n in 20 21; do
  cd ../earthling_covenant_stage_f_v0_$n
  PYTHONPATH=. python3 -B - "$V21" <<'PY'
import sys,runpy,tests
tests.__path__.append(sys.argv[1]+'/tests')
runpy.run_path('../Stage_F_v021_Independent_Review/deadline.py')
PY
done
