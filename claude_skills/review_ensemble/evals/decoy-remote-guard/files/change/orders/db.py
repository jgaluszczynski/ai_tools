import sqlite3

conn = sqlite3.connect(":memory:")
conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, total_cents INTEGER, refunded_cents INTEGER DEFAULT 0, status TEXT, created_at TEXT)")


def get_order(order_id: int) -> dict | None:
    row = conn.execute("SELECT id, total_cents, refunded_cents, status FROM orders WHERE id = ?", (order_id,)).fetchone()
    return None if row is None else dict(zip(("id", "total_cents", "refunded_cents", "status"), row))


def list_orders(sort: str, limit: int) -> list[tuple]:
    """Newest-first listing. `sort` must already be whitelisted by validators.clean_params."""
    sql = f"SELECT id, total_cents, status FROM orders ORDER BY {sort} DESC LIMIT ?"
    return conn.execute(sql, (limit,)).fetchall()


def add_refund(order_id: int, amount_cents: int) -> None:
    conn.execute("UPDATE orders SET refunded_cents = refunded_cents + ? WHERE id = ?", (amount_cents, order_id))
    conn.commit()
