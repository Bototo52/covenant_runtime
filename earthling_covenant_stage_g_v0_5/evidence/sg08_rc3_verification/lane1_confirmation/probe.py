from tests.test_stage_g_sg08 import *
from tests.test_stage_g_sg08 import _handoff_tree,_pilot_inputs,_votes,_build_approvals
roster=tuple(f"J{i}" for i in range(24))
inp={"root":_pilot_inputs()["root"]}
for mode in ('handoff','ballots'):
 with tempfile.TemporaryDirectory() as td:
  op=lambda:StageGHost.open(_handoff_tree,Path(td)/'db',Path(td)/'cp',roster)
  h=op();h.run_round(1,inp)
  if mode=='handoff':
   p=TopologyHandoffPlan("c1","root","c2",{})
   p=replace(p,projected_settlement=h.preview_topology_handoff(p,inp)['projected_settlement'])
   def interrupt(q):
    if q=='after_publish':raise InterruptedError
   try:h.apply_topology_handoff(p,_build_approvals(h,p),'mv',dry_run_inputs=inp,crash_hook=interrupt)
   except InterruptedError:pass
   print(h.tree.topology.paths['c1'],h.store.current_epoch())
   try:attest_register_loss(h,'L',F(1),'unit','event',['e'],1,'root','lab')
   except Exception as e:print('blocked',type(e),e)
   print(h.verify_host(),h.tree.topology.paths['c1'])
  else:
   purpose='sg08_authorize_replenishment'
   payload=dict(replenishment_id='aid',physical_id='phys:root',target_pool='live_stock',amount='3',target_round=2,scope_digest=compute_scope_for_commons(h.tree,'root')[2],evidence_digest='ev')
   h.record_sg08_attestation('donor',purpose,'phys:root','ev',compute_sg08_payload_digest(purpose,payload),1)
   old=h.store.last_audit_entry().seq
   try:h.authorize_live_replenishment('aid','root',F(3),2,'donor','ev',_votes(1,1))
   except SG08Error as e: print(e)
   print('audit entries added',h.store.last_audit_entry().seq-old)
   h.close();h=op()
   h.authorize_live_replenishment('aid','root',F(3),2,'donor','ev',_votes(5,2))
   h.close();h=op();print(h.ecology_status()['replenishments']['aid'].ballot_history,h.verify_host())
  h.close()
