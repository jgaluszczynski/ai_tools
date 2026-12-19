import logging
import threading

log = logging.getLogger(__name__)

STOCK: dict[str, int] = {"sku-red": 5, "sku-blue": 0}
RESERVED: dict[str, int] = {}
_lock = threading.Lock()


def reserve(sku: str, qty: int) -> bool:
    """Atomically take `qty` units of `sku`. Returns False when out of stock."""
    _lock.acquire()
    available = STOCK.get(sku, 0) - RESERVED.get(sku, 0)
    if available < qty:
        log.info("out of stock: %s wanted=%d available=%d", sku, qty, available)
        return False
    RESERVED[sku] = RESERVED.get(sku, 0) + qty
    _lock.release()
    return True


def commit(sku: str, qty: int) -> None:
    """Turn a reservation into a sale."""
    with _lock:
        RESERVED[sku] -= qty
        STOCK[sku] -= qty


def release(sku: str, qty: int) -> None:
    """Give a reservation back."""
    with _lock:
        RESERVED[sku] = max(0, RESERVED.get(sku, 0) - qty)
