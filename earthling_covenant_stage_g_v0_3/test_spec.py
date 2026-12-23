from prospective import *
import unittest
class Spec(unittest.TestCase):
    def test_normative(self):
        parts=[('root','B1',F(5,12),True,'hold',None),('root','B2',F(1,3),True,'move',None),
               ('root','C1',F(5,24),True,'hold',None),('root','C2',F(1,6),True,'move',None)]
        u=debit(parts+parts[:1])
        self.assertEqual(u,F(9,8))
        self.assertFalse(allowed(0,u,[1]))
        self.assertFalse(allowed(0,u,[2,F(9,8)]))
        self.assertFalse(allowed(F(1,8),u,[F(5,4)]))
        self.assertTrue(allowed(0,u,[F(5,4)]))
    def test_net_each_part_first(self):
        x=('root','a',F(1,4),True,'move','verified-1')
        y=('root','b',F(1,2),True,'move',None)
        self.assertEqual(debit([x,y,x,y]),F(1,2))
        with self.assertRaisesRegex(AssertionError,'gain reused'):
            debit([x,('root','c',F(1,4),True,'move','verified-1')])
    def test_branches(self):
        x=('left','a',F(1,3),False,'hold',None)
        y=('right','b',F(1,2),True,'move',None)
        self.assertEqual(debit([x,y,x]),F(5,6))
    def test_unresolved_records(self):
        with self.assertRaisesRegex(AssertionError,'resolve'):
            debit([('root','a',F(1),True,'hold',None),('root','a',F(1),True,'move',None)])
if __name__=='__main__':unittest.main(verbosity=2)
