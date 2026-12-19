import uuid


class PaymentTimeout(Exception):
    """The processor did not answer in time. The charge MAY have gone through."""


class PaymentClient:
    def charge(self, customer_id: str, amount_cents: int, idempotency_key: str | None = None) -> str:
        """Charge the card on file.

        The processor deduplicates charges that share an idempotency_key.
        After a PaymentTimeout the charge may have succeeded: only retry with
        the same idempotency_key, or the customer can be charged twice.
        """
        raise NotImplementedError("network call")


def new_idempotency_key() -> str:
    return uuid.uuid4().hex
