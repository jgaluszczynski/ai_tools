from shop import inventory
from shop.payments import PaymentClient


class CheckoutError(Exception):
    pass


def checkout(client: PaymentClient, customer_id: str, sku: str, qty: int, price_cents: int) -> str:
    if not inventory.reserve(sku, qty):
        raise CheckoutError("out of stock")
    try:
        return client.charge(customer_id, qty * price_cents)
    except Exception:
        inventory.release(sku, qty)
        raise
