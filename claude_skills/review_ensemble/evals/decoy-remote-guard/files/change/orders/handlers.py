from orders.db import add_refund, get_order, list_orders
from orders.validators import BadRequest, clean_params


def get_order_handler(raw: dict) -> dict:
    p = clean_params(raw)
    return get_order(p["order_id"]) or {"error": "not found"}


def list_orders_handler(raw: dict) -> dict:
    """GET /orders?sort=..&limit=.."""
    p = clean_params(raw)
    rows = list_orders(p["sort"], p["limit"])
    return {"orders": [{"id": r[0], "total_cents": r[1], "status": r[2]} for r in rows]}


def refund_handler(raw: dict) -> dict:
    """POST /orders/<id>/refund?amount_cents=..  -- partial refunds allowed, never more than was paid."""
    p = clean_params(raw)
    order = get_order(p["order_id"])
    if order is None:
        raise BadRequest("no such order")
    if p["amount_cents"] > order["total_cents"]:
        raise BadRequest("refund exceeds order total")
    add_refund(order["id"], p["amount_cents"])
    return {"refunded": p["amount_cents"]}
