FREE_DELIVERY = 5000


def delivery_fee(subtotal):
    if subtotal == 0 or subtotal >= FREE_DELIVERY:
        return 0
    return 550
