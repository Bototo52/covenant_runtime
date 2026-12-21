"""Proposals for Sal to decide. These do not count as violations of v0.14's detailed exception."""
import unittest
from probe import renew,registrar,history
class NoAutomaticRenewal(unittest.TestCase):
    def test_refiling_same_ordinary_cut_carries_deadline(self):
        self.assertEqual([r[1] for r in renew(False,'roll')],[r[1] for r in renew(False,'single')])
    def test_refiling_same_exception_carries_deadline(self):
        self.assertEqual([(r[1],r[-1]) for r in renew(True,'roll')],[(r[1],r[-1]) for r in renew(True,'single')])
    def test_new_id_while_old_term_is_live_does_not_reset_review(self):
        self.assertEqual([r[0] for r in history('rename')],[r[0] for r in history('same')])

class PermanentSeparation(unittest.TestCase):
    def test_confirmed_loss_still_bars_original_panel(self):
        self.assertEqual(registrar('UV','QR','QR'),('1/2',None))
    def test_confirmed_loss_still_bars_original_second_panel(self):
        self.assertEqual(registrar('UV','QR','QR',True),('1/2',None))
    def test_original_panel_cannot_split_into_confirmers_and_order_writers(self):
        self.assertEqual(registrar('UV','QR','QR',registrars='UVQR'),('1/2',None))
if __name__=='__main__':unittest.main(verbosity=2)
