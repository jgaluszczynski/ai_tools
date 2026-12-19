import time

from shop import inventory
from shop.payments import PaymentClient, PaymentTimeout, new_idempotency_key

MAX_ATTEMPTS = 3


class CheckoutError(Exception):
    pass


def _charge_with_retry(client: PaymentClient, customer_id: str, amount_cents: int) -> str:
    """Retry transient processor timeouts with exponential backoff."""
    for attempt in range(MAX_ATTEMPTS):
        try:
            return client.charge(customer_id, amount_cents, idempotency_key=new_idempotency_key())
        except PaymentTimeout:
            if attempt == MAX_ATTEMPTS - 1:
                raise
            time.sleep(0.2 * 2**attempt)
    raise AssertionError("unreachable")


def checkout(client: PaymentClient, customer_id: str, sku: str, qty: int, price_cents: int) -> str:
    if not inventory.reserve(sku, qty):
        raise CheckoutError("out of stock")
    try:
        charge_id = _charge_with_retry(client, customer_id, qty * price_cents)
    except Exception:
        inventory.release(sku, qty)
        raise
    inventory.commit(sku, qty)
    return charge_id
