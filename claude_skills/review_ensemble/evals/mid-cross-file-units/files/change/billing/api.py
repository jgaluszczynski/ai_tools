"""HTTP handlers (framework-agnostic: each takes a dict of query params)."""
from datetime import datetime, timedelta, timezone

from billing.csv_export import invoice_filename, invoice_to_csv
from billing.invoice import build_invoice, charge_invoice, recent_orders
from billing.payments import PaymentClient

_client = PaymentClient()


def _month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    nxt = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=timezone.utc)
    return start, nxt


def post_monthly_invoice(params: dict) -> dict:
    """POST /invoices?customer=..&year=..&month=..  -- builds and charges."""
    start, end = _month_bounds(int(params["year"]), int(params["month"]))
    inv = build_invoice(params["customer"], start, end)
    inv = charge_invoice(_client, inv)
    return {
        "customer": inv.customer_id,
        "total": inv.total,
        "charge_id": inv.charge_id,
        "lines": len(inv.lines),
    }


def get_invoice_csv(params: dict) -> tuple[str, str]:
    """GET /invoices.csv?customer=..&year=..&month=.."""
    start, end = _month_bounds(int(params["year"]), int(params["month"]))
    inv = build_invoice(params["customer"], start, end)
    return invoice_filename(inv), invoice_to_csv(inv)


def get_dashboard(params: dict) -> dict:
    """GET /dashboard?customer=..  -- last week's orders."""
    orders = recent_orders(params["customer"], days=int(params.get("days", 7)))
    return {
        "customer": params["customer"],
        "orders": [{"id": o.id, "total_cents": o.total_cents} for o in orders],
        "as_of": (datetime.now(tz=timezone.utc) - timedelta(seconds=0)).isoformat(),
    }
