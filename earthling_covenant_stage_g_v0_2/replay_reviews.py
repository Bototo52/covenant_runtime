from pathlib import Path
import sys,subprocess as sp,os,shlex
out = Path(sys.argv[1]) if len(sys.argv) == 2 else Path('review-replay')
out.mkdir(exist_ok=True, parents=True)
ev=Path('evidence')
bad=[]
def run(key,cmd,rc=0,pp='.'):
    args=shlex.split(cmd)
    r=sp.run([sys.executable,'-B',*args],text=True,env=dict(os.environ,PYTHONPATH=pp),stdout=sp.PIPE,stderr=sp.STDOUT)
    text=r.stdout.replace(str(Path.cwd()),'.')
    (out/(key+'.txt')).write_text(text)
    ok=r.returncode==rc
    if key=='old02': ok &= len([x for x in text.splitlines() if x.startswith('FAIL')])==1 and 'FAIL indivisible_partial_recognition' in text
    if key=='old12': ok &= 'FAIL: test_overlap_only_when_effective' in text and 'FAILED (failures=1)' in text
    if not ok:bad.append(key)
    print(key, 'OK' if ok else 'CHECK',r.returncode,cmd,flush=True)
for ver,names in [(14,'test_gate_findings test_policy_options probe'),(15,'test_v015 test_clock_edges replay_clock joint referrals recategorize'),(16,'test_v016 neighbors ceilings tiers'),(17,'test_v017 probe_slack probe_nested_ceiling'),(18,'test_v018_independent test_review_overlap review_scope cross_review'),(19,'test_v019_review probe_bystander probe_operating')]:
    path=f'evidence/independent_review_v0_{ver}'
    for name in names.split():
        run(f'v0{ver}_'+name,path+'/'+name+'.py',pp='.:'+path)
for ver,name,orig in [(14,'timing_grid','v014_timing_grid'),(15,'grid','v015_grid'),(15,'series','v015_series'),(16,'compare16','v016_compare'),(16,'rotation','v016_rotation'),(17,'grid_slack',''),(18,'grid','v018_grid144')]:
    path=f'evidence/independent_review_v0_{ver}'
    csv=out/f'v0{ver}_{name}.csv'
    run(f'v0{ver}_{name}',f'{path}/{name}.py {csv}',pp='.:'+path)
    if orig:
        same=csv.read_bytes()==(ev/f'stage_f_{orig}.csv').read_bytes()
        print('baseline CSV',orig,same,flush=True)
        if not same: bad.append(orig)
for script in ['second_opinion_v0_17/test_shared_supply','second_opinion_v0_17/check_grid','v018_supplement_boundaries/test_v018_boundaries','v018_supplement_guard/test_v018_boundaries','v018_supplement_guard/test_v018_guard','v018_open_items/parent_absorbs_kept_back']:
    run(script.replace('/','_'),'evidence/'+script+'.py',pp='.:evidence/independent_review_v0_17:evidence/'+script.split('/')[0])
for name in ['test_amendment2','test_review_clock','test_order_accounting','test_gate_v12_decisions','test_v05_followup','test_v06_interactions','test_e02_followup','test_stage_e_review']:
    run(name,name+'.py'+(' .' if name in ['test_gate_v12_decisions','test_v05_followup'] else ''))
run('old02','evidence/independent_review_v0_2/review.py .',1)
run('oracle02','evidence/independent_review_v0_2/oracle.py .')
run('old12','evidence/independent_review_v0_12/test_v012_retest.py',1)
run('policy12','evidence/independent_review_v0_12/test_amendment3_policy.py')
for name in ('stage_f_v018_checks','stage_f_v019_checks','stage_f_v020_checks','stage_f_v021_checks','stage_f_v022_checks','stage_f_v023_checks','stage_f_v024_checks','test_stage_e_acceptance','test_stage_e_adversarial'):
    run(name,'-m unittest -v tests.'+name)
for name in ['test_independent','test_controls']:
    folder='evidence/independent_review_v0_21'
    run('v021_'+name,folder+'/'+name+'.py',pp='.:'+folder)
for name in ('repro_transfer_protection','repro_overdue_protection'):
    run('v022_'+name,'evidence/peer_review_v0_22/'+name+'.py')
for name in ('probe_f','probe_f_initial'):
    run('v023_'+name,'evidence/peer_review_v0_23/'+name+'.py')
print('Issues',bad)
sys.exit(bool(bad))
