"""Request validation. Every handler in handlers.py must pass its raw params through clean_params()."""

ALLOWED_SORTS = {"created_at", "total_cents", "status"}
MAX_LIMIT = 100


class BadRequest(Exception):
    pass


def clean_params(raw: dict) -> dict:
    """Return validated params: sort is whitelisted, limit is an int in 1..MAX_LIMIT, order_id is an int."""
    sort = raw.get("sort", "created_at")
    if sort not in ALLOWED_SORTS:
        raise BadRequest(f"bad sort {sort!r}")
    try:
        limit = int(raw.get("limit", 20))
    except (TypeError, ValueError):
        raise BadRequest("limit must be an integer")
    out = {"sort": sort, "limit": max(1, min(limit, MAX_LIMIT))}
    if "order_id" in raw:
        try:
            out["order_id"] = int(raw["order_id"])
        except (TypeError, ValueError):
            raise BadRequest("order_id must be an integer")
    if "amount_cents" in raw:
        try:
            out["amount_cents"] = int(raw["amount_cents"])
        except (TypeError, ValueError):
            raise BadRequest("amount_cents must be an integer")
        if out["amount_cents"] <= 0:
            raise BadRequest("amount_cents must be positive")
    return out
