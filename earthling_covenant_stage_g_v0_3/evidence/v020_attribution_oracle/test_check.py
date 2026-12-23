"""Positive and negative controls. No release imports."""
import io
from contextlib import redirect_stdout
from fractions import Fraction as F
import unittest
import check

class Controls(unittest.TestCase):
    def setUp(self):
        capture=redirect_stdout(io.StringIO())
        capture.__enter__()
        self.addCleanup(capture.__exit__,None,None,None)
        self.rows=[check.predict(*key) for key in check.settings()]
        self.nested=dict(got=('1/2','5/6','1/2'),extraction={'root':'11/6'},
                         realloc_A=(('a',F(1,6),('mid-moves',)),),realloc_C=(),
                         loss_L='0',loss_M='1/6')

    def test_full_grid(self):
        self.assertEqual(len(self.rows),72)
        self.assertEqual(check.check(self.rows),0)
        self.assertEqual(check.check(reversed(self.rows)),0)

    def test_missing_or_repeated(self):
        for rows in [self.rows[:-1],self.rows[:-1]+[self.rows[0]]]:
            with self.assertRaises(ValueError):
                check.check(rows)

    def test_counterfactual_transfer(self):
        for r in self.rows:
            r['realloc']=check.solo(r['h'],r['r'])
        self.assertEqual(check.check(self.rows),30)

    def test_silently_skipped_setting(self):
        self.rows[0]['applied']='-'
        self.assertEqual(check.check(self.rows),1)

    def test_recipient_counted_twice(self):
        self.assertEqual(check.reconcile(self.nested),0)
        self.nested.update(loss_M='0',realloc_C=(('c',F(1,6),('root-holds-c',)),))
        self.assertGreater(check.reconcile(self.nested),0)

    def test_phantom_transfer(self):
        self.nested.update(loss_M='0',loss_L='1/6',realloc_A=(('a',F(8,75),('mid-moves','root-holds-c')),))
        self.assertGreater(check.reconcile(self.nested),0)

if __name__=='__main__':
    unittest.main(verbosity=2)
