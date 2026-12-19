from datetime import datetime, timedelta, timezone

from billing.models import Order

_NOW = datetime.now(tz=timezone.utc)

ORDERS = [
    Order(1, "acme", 1999, _NOW - timedelta(days=3)),
    Order(2, "acme", 4500, _NOW - timedelta(days=12)),
    Order(3, "acme", 12000, _NOW - timedelta(days=45)),
    Order(4, "globex", 750, _NOW - timedelta(days=1)),
]


def orders_for(customer_id: str) -> list[Order]:
    return [o for o in ORDERS if o.customer_id == customer_id]
