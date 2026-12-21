"""Rule D size ceilings after the old recognition lapses. Only B can exhaust the supply by itself."""
from fractions import Fraction as F
from unittest import TestCase, main
from approval_term import example

class Term(TestCase):
    def test_ordinary_expiry_and_formal_refusal(self):
        for options in [(None,True),(0,False)]:
            self.assertEqual(example(*options)[0],[(F(2,3),F(4,3)),(0,2)])

    def test_supported_renewal(self):
        self.assertEqual(example(1)[0],[(F(2,3),F(4,3))]*2)

    def test_zero_support_after_expiry(self):
        p,_,_=example(0)
        self.assertEqual(p[0],(F(2,3),F(4,3)))
        self.assertEqual(p[1],(0,2))

    def test_partial_support_after_expiry(self):
        p,_,_=example(F(1,4))
        self.assertEqual(p[0],(F(2,3),F(4,3)))
        self.assertEqual(sum(p[1]),2)
        self.assertLessEqual(p[1][0],F(1,4))

if __name__=='__main__':
    main(verbosity=2)
