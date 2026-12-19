import sqlite3

conn = sqlite3.connect(":memory:")
conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, total_cents INTEGER, refunded_cents INTEGER DEFAULT 0, status TEXT, created_at TEXT)")


def get_order(order_id: int) -> dict | None:
    row = conn.execute("SELECT id, total_cents, refunded_cents, status FROM orders WHERE id = ?", (order_id,)).fetchone()
    return None if row is None else dict(zip(("id", "total_cents", "refunded_cents", "status"), row))
