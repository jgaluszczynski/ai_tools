class PaymentClient:
    """Thin wrapper over the card processor."""

    def __init__(self):
        self.charges = []

    def charge(self, customer_id: str, amount_cents: int) -> str:
        """Charge `amount_cents` (integer cents) to the customer's card on file."""
        amount_cents = int(amount_cents)  # processor wants an integer
        if amount_cents <= 0:
            raise ValueError("amount must be positive")
        self.charges.append((customer_id, amount_cents))
        return f"ch_{len(self.charges)}"
