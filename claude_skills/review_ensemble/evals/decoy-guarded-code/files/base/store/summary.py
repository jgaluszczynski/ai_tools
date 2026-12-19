from store.products import Product


def product_summary(product: Product) -> dict:
    return {"sku": product.sku, "price": product.price_cents / 100}
