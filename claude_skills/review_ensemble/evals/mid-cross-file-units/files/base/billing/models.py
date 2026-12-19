"""Billing domain objects.

Money is always stored as integer cents. Timestamps are timezone-aware UTC
datetimes (see store.py, which builds them with tz=timezone.utc).
"""
from dataclasses import dataclass
from datetime import datetime


@dataclass
class Order:
    id: int
    customer_id: str
    total_cents: int
    created_at: datetime  # tz-aware, UTC
    status: str = "paid"
