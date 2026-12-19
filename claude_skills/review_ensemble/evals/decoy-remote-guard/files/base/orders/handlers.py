from orders.db import get_order
from orders.validators import clean_params


def get_order_handler(raw: dict) -> dict:
    p = clean_params(raw)
    return get_order(p["order_id"]) or {"error": "not found"}
