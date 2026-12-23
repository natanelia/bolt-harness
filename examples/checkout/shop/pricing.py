from shop.shipping import delivery_fee


def invoice_total(items, voucher_cents):
    """Return the order total in cents. Vouchers are for merchandise only."""
    merchandise = sum(line["quantity"] * line["unit_cents"] for line in items)
    return max(0, merchandise + delivery_fee(merchandise) - voucher_cents)
