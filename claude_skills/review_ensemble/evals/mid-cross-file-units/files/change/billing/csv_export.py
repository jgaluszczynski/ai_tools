"""CSV rendering for invoices."""
import csv
import io

from billing.invoice import Invoice

HEADER = ["order_id", "description", "amount_usd"]


def _fmt(amount: float) -> str:
    return f"{amount:.2f}"


def invoice_to_csv(inv: Invoice) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(HEADER)
    for line in inv.lines:
        writer.writerow([line.order_id, line.description, _fmt(line.amount)])
    writer.writerow([])
    writer.writerow(["", "Subtotal", _fmt(inv.subtotal)])
    writer.writerow(["", "Tax", _fmt(inv.tax)])
    writer.writerow(["", "Total", _fmt(inv.total)])
    return buf.getvalue()


def invoice_filename(inv: Invoice) -> str:
    start = inv.period_start.strftime("%Y-%m-%d")
    end = inv.period_end.strftime("%Y-%m-%d")
    safe_customer = "".join(ch for ch in inv.customer_id if ch.isalnum() or ch in "-_")
    return f"invoice-{safe_customer}-{start}-{end}.csv"
