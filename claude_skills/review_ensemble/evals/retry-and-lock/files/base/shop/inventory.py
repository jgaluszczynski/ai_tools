import threading

STOCK: dict[str, int] = {"sku-red": 5, "sku-blue": 0}
_lock = threading.Lock()


def reserve(sku: str, qty: int) -> bool:
    """Atomically take `qty` units of `sku`. Returns False when out of stock."""
    with _lock:
        if STOCK.get(sku, 0) < qty:
            return False
        STOCK[sku] -= qty
        return True


def release(sku: str, qty: int) -> None:
    with _lock:
        STOCK[sku] = STOCK.get(sku, 0) + qty
