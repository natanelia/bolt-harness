import unittest

from shop.pricing import invoice_total


class Checkout(unittest.TestCase):
    def test_voucher_cannot_pay_shipping(self):
        cart = [{"quantity": 2, "unit_cents": 1200}]
        self.assertEqual(invoice_total(cart, 3000), 550)

    def test_free_shipping_uses_original_subtotal(self):
        cart = [{"quantity": 5, "unit_cents": 1000}]
        self.assertEqual(invoice_total(cart, 3000), 2000)

    def test_discount_below_subtotal(self):
        self.assertEqual(invoice_total([{"quantity": 1, "unit_cents": 900}], 100), 1350)

    def test_empty_cart(self):
        self.assertEqual(invoice_total([], 0), 0)
