"""Monthly invoices: collect a customer's orders for a period, add tax, charge."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from billing.payments import PaymentClient
from billing.store import orders_for

TAX_RATE = 0.0825
MIN_INVOICE = 1.00  # dollars; smaller invoices roll over to next month


@dataclass
class InvoiceLine:
    order_id: int
    description: str
    amount: float  # dollars


@dataclass
class Invoice:
    customer_id: str
    period_start: datetime
    period_end: datetime
    lines: list[InvoiceLine] = field(default_factory=list)
    subtotal: float = 0.0
    tax: float = 0.0
    total: float = 0.0
    charge_id: str | None = None

    @property
    def is_billable(self) -> bool:
        return self.total >= MIN_INVOICE


def _to_dollars(cents: int) -> float:
    return round(cents / 100, 2)


def build_invoice(customer_id: str, period_start: datetime, period_end: datetime) -> Invoice:
    """Build an invoice for orders created in [period_start, period_end).

    Both bounds must be tz-aware UTC datetimes, like Order.created_at.
    """
    inv = Invoice(customer_id, period_start, period_end)
    for order in orders_for(customer_id):
        if order.status != "paid":
            continue
        if not (period_start <= order.created_at < period_end):
            continue
        inv.lines.append(
            InvoiceLine(order.id, f"Order #{order.id}", _to_dollars(order.total_cents))
        )
    inv.subtotal = round(sum(line.amount for line in inv.lines), 2)
    inv.tax = round(inv.subtotal * TAX_RATE, 2)
    inv.total = round(inv.subtotal + inv.tax, 2)
    return inv


def charge_invoice(client: PaymentClient, inv: Invoice) -> Invoice:
    """Charge a billable invoice once. Returns the invoice with charge_id set."""
    if inv.charge_id is not None:
        return inv
    if not inv.is_billable:
        return inv
    inv.charge_id = client.charge(inv.customer_id, inv.total)
    return inv


def recent_orders(customer_id: str, days: int = 7) -> list:
    """Orders from the last `days` days, newest first, for the dashboard."""
    cutoff = datetime.now() - timedelta(days=days)
    recent = [o for o in orders_for(customer_id) if o.created_at >= cutoff]
    return sorted(recent, key=lambda o: o.created_at, reverse=True)
