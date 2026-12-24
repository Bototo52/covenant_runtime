"""Two-handle ballot races and immediate retries, using only public APIs."""
import unittest
from fractions import Fraction as F
import SG08_RC1_Lane1_Regression as prior
from tests.test_stage_g_sg08 import _handoff_tree
from stage_g.host import StageGHost
from stage_g.ecology import SG08Error
from pathlib import Path

class Controls(unittest.TestCase):
    def setUp(self):
        x=self.x=prior.InitialBallots()
        x.setUp()
        self.addCleanup(x.doCleanups)

    def race(self, accept):
        x=self.x
        h2=StageGHost.open(_handoff_tree,x.db,Path(x.tmp.name)/"cp",tuple(f"J{i}" for i in range(24)))
        self.addCleanup(h2.close)
        def other(phase):
            if phase!="before_publish": return
            def submit():
                h2.authorize_live_replenishment("aid","root",F(3),2,"donor","ev",prior.votes(1,2 if accept else 1))
            if accept: submit()
            else:
                with self.assertRaisesRegex(SG08Error,"below_quorum"): submit()
        with self.assertRaisesRegex(SG08Error,"stale"):
            x.submit(prior.votes(5,1 if accept else 2),hook=other)
        x.reopen()
        b=x.record().ballot_history
        self.assertEqual([(v.seq,v.approved) for v in b],[(1,accept)])
        if not accept: x.submit(prior.votes(5,2))
        x.h.run_round(2,{})
        x.reopen()
        self.assertEqual(x.record().credited_amount,"3")
        self.assertEqual(len(x.record().ballot_history),1 if accept else 2)
        self.assertEqual(x.h.verify_host(),[])

    def test_other_approves_first(self): self.race(True)
    def test_other_rejects_first(self): self.race(False)

    def test_retry_after_interrupted_rejection_on_live_handle(self):
        x=self.x
        def crash(phase):
            if phase=="after_publish": raise InterruptedError()
        with self.assertRaises(InterruptedError): x.submit(prior.votes(1,1),hook=crash)
        x.submit(prior.votes(5,2))
        x.h.run_round(2,{})
        x.reopen()
        self.assertEqual([(v.seq,v.approved) for v in x.record().ballot_history],[(1,False),(2,True)])
        self.assertEqual(x.record().credited_amount,"3")
        self.assertEqual(x.h.verify_host(),[])

if __name__=="__main__": unittest.main(verbosity=2)
