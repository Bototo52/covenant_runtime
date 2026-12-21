"""Physical attribution and authority controls. Run with python3 -B -m unittest tests.stage_f_v020_checks."""
from dataclasses import replace
from fractions import Fraction as F
from itertools import product
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from stage_f import attribution
from stage_f.coupling import ContinuityException, InvariantError
from stage_f.holon import CaseKind
from tests import stage_f_v019_checks as previous
from tests.stage_f_fixtures import (
    APPEAL_VOTES, PANEL, VOTES, REVIEW_VOTES, REGISTRAR_VOTES, backed, got)
import stage_f.coupling as coupling

KIT = Path(__file__).resolve().parents[1] / "evidence" / "v020_attribution_oracle"
sys.path.insert(0, str(KIT))
import nested
import probe_option_a
sys.path.pop(0)


class PhysicalAttribution(unittest.TestCase):
    def test_72_settings(self):
        count = 0
        for h0,h,r in product(range(2,6),range(9),range(6,9)):
            if h + r > 12:
                continue
            count += 1
            with self.subTest(hold=h0,h=h,r=r):
                row = probe_option_a.run(F(h0,8),F(h,8),F(r,8))
                self.assertEqual((row["applied"],row["problems"]),("A+root",0))
                cut = F(3,4)-row["holder"]
                gain = row["receiver"]-F(3,4)
                idle = F(3,2)-row["extraction"]
                self.assertEqual(cut, gain+idle)
                self.assertEqual(row["realloc"], gain)
                self.assertEqual((row["kept_back"],row["exception_cost"],row["loss"]), (idle,)*3)
        self.assertEqual(count,72)

    def test_eight_placements(self):
        for child,mid,root in product((False,True),repeat=3):
            with self.subTest(child=child,mid=mid,root=root):
                row = nested.run(child,mid,root)
                self.assertFalse(row["problems"])
                a,b,c=map(F,row["got"])
                u,v=map(F,(row["loss_L"],row["loss_M"]))
                ta,tc=(sum((x[1] for x in row["realloc_"+n]),F()) for n in "AC")
                self.assertEqual(a+b,F(row["extraction"]["mid"]))
                self.assertEqual(a+b+c,F(row["extraction"]["root"]))
                self.assertEqual(F(2,3)-a,u+ta)
                self.assertEqual(F(2,3)-c,v+tc)
                self.assertEqual(b-F(2,3),ta+tc)
                self.assertEqual(u+v,2-a-b-c)
                self.assertEqual((F(row["kept_back_A"]),F(row["root_cost"])),(u,v))
                if child and (mid or root):
                    self.assertEqual((a,b),(F(1,2),F(5,6)))
                    self.assertEqual((ta,tc,u,v),(F(1,6),0,0,F(1,6) if root else 0))
                    if mid:
                        self.assertEqual(row["realloc_A"],(("a",F(1,6),("mid-moves",)),))

    def test_same_tier_proportions_and_slack(self):
        a,b,c = ((n,n) for n in 'ABC')
        ancestors = {n:(n,"top") for n in "ABC"} | {"top":("top",)}
        auto={a:F(3),b:F(1),c:F(1)}
        for gain in (F(2),F(5)):
            paid={a:F(),b:F(),c:1+gain}
            moves,held,extra=attribution.match(ancestors,auto,paid,{"top":"o"},auto)
            self.assertEqual([m.amount for m in moves],[min(4,gain)*F(3,4),min(4,gain)*F(1,4)])
            self.assertEqual(sum(held.values()),max(0,4-gain))
            self.assertEqual(sum(extra.values()),max(0,gain-4))
            attribution.verify(ancestors,auto,paid,{"top":"o"},moves,held,extra)
            with self.assertRaises(ArithmeticError):
                attribution.verify(ancestors,auto,paid,{"top":"o"},moves+moves[:1],held,extra)

    def test_joint_partial_cut_bars_both_panels(self):
        t,x,cases=previous.ParentReassignment()._setup()
        exc=ContinuityException(F(5),"greater loss","winter","lab",True,True,APPEAL_VOTES,PANEL,loss_id="L")
        t.issue_panel_order("hold",cases["A"],{("A","holder"):F(1,4)},"preserve",VOTES,PANEL,2,2,backed(t,exc,"A"))
        t.issue_panel_order("parent",cases["root"],{("A","holder"):F(1,4),("B","receiver"):F(7,8)},
                            "share",previous.PARENT_VOTES,previous.EXTRA_ROSTER,2,2)
        r=t.run_round(2,x)
        self.assertEqual(r.nodes["A"].exception_affected,((("A","holder"),F(3,8)),))
        self.assertEqual(r.nodes["A"].reallocation_cuts,(("holder",F(1,8),("parent",)),))
        self.assertEqual(r.nodes["root"].record.payload["preservation_transfers"],
                         (("parent",("A","holder"),("B","receiver"),F(1,8)),))
        reviews=[c for c,_ in t.review_queue() if c.kind in (CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT)]
        self.assertEqual({c.kind for c in reviews},{CaseKind.WITHHELD,CaseKind.REALLOCATION_CUT})
        for case in reviews:
            for panel in (VOTES,previous.PARENT_VOTES):
                with self.assertRaises(PermissionError):
                    t.complete_review(case.case_id,"involved",panel,previous.EXTRA_ROSTER)
            t.complete_review(case.case_id,"independent",REVIEW_VOTES,previous.EXTRA_ROSTER)

    def test_missing_approval_cannot_be_created_by_matching(self):
        # Root can operate alone as a pure transfer. It cannot incur a new debit to
        # M when the child's order causes a residual and C has never approved it.
        def without_c(t,e,n):
            if n!='root':
                return backed(t,e,n)
            t.register_loss("M",F(5),"units","loss",("doc2",),2,n,"lab",True,REGISTRAR_VOTES,PANEL)
            return e
        with patch.object(nested,'backed',without_c):
            r=nested.run(True,True,True)
        self.assertEqual(F(r["loss_M"]),0)
        self.assertNotEqual(len(r["applied"]),3)
        self.assertFalse(r["problems"])

    def test_ceiling_cannot_be_rescued_by_matching(self):
        t,x,cases=previous.ParentReassignment()._setup()
        exc=ContinuityException(F(1,4),"greater loss","winter","lab",True,True,APPEAL_VOTES,PANEL,loss_id="L")
        t.issue_panel_order("hold",cases["A"],{("A","holder"):F(1,2)},"preserve",VOTES,PANEL,2,2,backed(t,exc,"A"))
        t.issue_panel_order("parent",cases["root"],{("A","holder"):F(1,2),("B","receiver"):F(1)},
                            "move",previous.PARENT_VOTES,previous.EXTRA_ROSTER,2,2)
        r=t.run_round(2,x)
        self.assertIn("ceiling",r.nodes["A"].panel_order_set_aside or "")
        self.assertIsNone(r.nodes["A"].panel_order_applied)
        self.assertEqual((t.loss_usage("L"),got(r,"A","B")),(0,(F(1,2),1)))

    def test_lost_independence_prevents_transfer(self):
        t,x,cases=previous.ParentReassignment()._setup()
        t.issue_panel_order("parent",cases["root"],{("A","holder"):F(1,2),("B","receiver"):F(1)},
                            "move",previous.PARENT_VOTES,previous.EXTRA_ROSTER,2,2)
        x["B"]=replace(x["B"],sponsors={"receiver":"X1"})
        r=t.run_round(2,x)
        self.assertIsNone(r.nodes["root"].panel_order_applied)
        self.assertEqual(got(r,"A","B"),(F(3,4),F(3,4)))
        self.assertEqual(r.nodes["A"].reallocation_cuts,())

    def test_isolated_operating_guard(self):
        real=coupling.proportional_fill
        def alter(asks,*args,**kwargs):
            result=real(asks,*args,**kwargs)
            return {**result,("B","b"):F(1)} if asks.get(("B","b"))==1 else result
        for tier in ("mid","root"):
            t,x=previous.SourceEligibilityOperating()._fixture(tier)
            before=t.checkpoint(),t.state
            with patch.object(coupling,"proportional_fill",side_effect=alter):
                with self.assertRaisesRegex(InvariantError,"non-preservation service"):
                    t.run_round(1,x)
            self.assertEqual(before,(t.checkpoint(),t.state))

    def test_joint_headroom_with_two_disjoint_debits(self):
        # Each child withholds 1/4. The parent repeats both cuts. There is
        # room for the lawful 1/2, but an extra quarter reaches the ceiling.
        from tests.test_stage_f_interactions import steady, order, exception
        from tests.stage_f_fixtures import Holon, HolonTree, NodeRoundInput, commons, person, recognize
        children = tuple(Holon(n,(Holon(n+"1"),Holon(n+"2")),commons(21)) for n in "MN")
        t=HolonTree(Holon("root",(*children,Holon("C")),commons(F(43,2))))
        x={n:NodeRoundInput((person(n.lower(),2,0,0,n=="C"),)) for n in ("M1","M2","N1","N2","C")}
        recognize(t,x)
        rep=t.run_round(1,steady(t,x,1,"M","N","root"))
        terms={"M1":F(1,8),"N1":F(1,8),"M2":F(3,8),"N2":F(3,8)}
        for n in ("M","N","root"):
            order(t,rep,n,{k:v for k,v in terms.items() if n=="root" or k.startswith(n)},exception(F(3,4)))
        r=t.run_round(2,x)
        self.assertEqual(t.loss_usage("winter"), F(1,2))
        self.assertEqual(got(r,*terms),tuple(terms.values()))
        self.assertEqual(r.nodes["root"].record.payload["commons"]["exception_used"][4],0)
        self.assertFalse(t.problems(t.checkpoint()))

    def test_operating_ceiling_without_shortage(self):
        # Isolate the ordinary ceiling, even when the shortfall branch is false.
        from tests.stage_f_fixtures import Holon, HolonTree, NodeRoundInput, commons, person, recognize
        real=coupling.proportional_fill
        for tier in ("mid","root"):
            child=Holon("B",commons=commons())
            if tier=="mid":
                child=Holon("mid",(child,),commons(100,flow=F(3)))
            tree=HolonTree(Holon("root",(child,),commons(100,flow=F(7 if tier=="mid" else 3))))
            x={"B":NodeRoundInput((person("b",0,4,0),))}
            recognize(tree,x)
            before=tree.checkpoint(),tree.state
            def alter(asks,*args,**kw):
                if asks.get(("B","b"))==4:
                    return {("B","b"):F(4)}
                return real(asks,*args,**kw)
            with patch.object(coupling,"proportional_fill",side_effect=alter):
                with self.assertRaisesRegex(InvariantError,tier+": non-preservation service 4 exceeds ordinary allowance 3"):
                    tree.run_round(1,x)
            self.assertEqual(before,(tree.checkpoint(),tree.state))
            self.assertEqual(got(tree.run_round(1,x),"B"),(F(3),))

    def test_inactive_registration_cannot_substitute_another_loss(self):
        t,x,cases=previous.ParentReassignment()._setup()
        t.register_loss("other",F(5),"units","other",("other-doc",),2,"A","lab",True,REGISTRAR_VOTES,PANEL)
        exc=ContinuityException(F(5),"greater loss","winter","lab",True,True,APPEAL_VOTES,PANEL,loss_id="L")
        order=t.issue_panel_order("hold",cases["A"],{("A","holder"):F(1,2)},"hold",VOTES,PANEL,2,2,exc)
        self.assertIsNone(order.loss_id)
        report=t.run_round(2,x)
        self.assertIsNone(report.nodes["A"].panel_order_applied)
        self.assertEqual(t.loss_usage("other"),0)

    def test_dissenter_and_separate_loss_source_cannot_review(self):
        from stage_b.verification import PanelVote
        from tests.test_stage_f_independence import OwnReview
        c=OwnReview()
        c.setUp()
        c.register()
        c.approve()
        exc=ContinuityException(F(5),"greater loss","d1","T",True,True,APPEAL_VOTES,PANEL,loss_id="winter")
        case=c.first.nodes["root"].open_cases[0].case_id
        c.tree.issue_panel_order("o",case,{("A","a"):F(1,2),("B","b"):F(1,10)},"hold",
                                 (*VOTES,PanelVote("D",False)),PANEL|{"D"},2,2,exc)
        self.assertEqual(c.b(2),F(1,10))
        event=c.waiting(CaseKind.WITHHELD)
        for person in ("D","lab"):
            with self.subTest(person=person),self.assertRaises(PermissionError):
                c.close(event,[person,"Q"])

    def test_lapsed_order_cannot_block_independent_amendment(self):
        from tests.test_stage_f_independence import OwnReview
        c=OwnReview()
        c.setUp()
        c.register()
        c.approve()
        c.order()
        c.sponsor(B="P2")
        self.assertEqual(c.b(2),F(1,2))
        c.sponsor()
        self.assertEqual(c.b(3),F(1,2))
        c.amend(6,["P1","Q"],4)
        self.assertEqual(c.b(4),F(1,2))

    def test_nested_overlapping_idle_is_reported_once_at_outer_tier(self):
        from tests.random_orders import play
        for seed in (520, 766, 946, 1019, 1086, 1142):
            with self.subTest(seed=seed):
                self.assertEqual(play(seed)[0], [])
