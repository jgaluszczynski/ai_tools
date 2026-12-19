from store.products import CURRENCY_SYMBOLS, Product, average_rating

SUPPORTED_CURRENCIES = ("USD", "EUR", "GBP")


def product_summary(product: Product, currency: str = "USD") -> dict:
    if currency not in SUPPORTED_CURRENCIES:
        raise ValueError(f"unsupported currency {currency}")
    summary = {
        "sku": product.sku,
        "price": f"{CURRENCY_SYMBOLS[currency]}{product.price_cents / 100:.2f}",
    }
    if not product.reviews:
        summary["rating"] = None
        return summary
    summary["rating"] = average_rating(product.reviews)
    return summary
