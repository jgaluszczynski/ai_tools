from datetime import datetime, timedelta, timezone

from billing.csv_export import invoice_filename, invoice_to_csv
from billing.invoice import Invoice, InvoiceLine, build_invoice


def _period(days_back: int):
    end = datetime.now(tz=timezone.utc) + timedelta(seconds=1)
    return end - timedelta(days=days_back), end


def test_build_invoice_sums_lines_and_tax():
    start, end = _period(30)
    inv = build_invoice("acme", start, end)
    assert [line.order_id for line in inv.lines] == [1, 2]
    assert inv.subtotal == 64.99
    assert inv.tax == round(64.99 * 0.0825, 2)


def test_build_invoice_empty_period():
    start, end = _period(0)
    inv = build_invoice("acme", start, start)
    assert inv.lines == [] and inv.total == 0.0 and not inv.is_billable


def test_csv_has_totals():
    inv = Invoice("acme", datetime(2026, 1, 1), datetime(2026, 2, 1),
                  lines=[InvoiceLine(1, "Order #1", 19.99)], subtotal=19.99, tax=1.65, total=21.64)
    out = invoice_to_csv(inv)
    assert "Total,21.64" in out
    assert invoice_filename(inv) == "invoice-acme-2026-01-01-2026-02-01.csv"
