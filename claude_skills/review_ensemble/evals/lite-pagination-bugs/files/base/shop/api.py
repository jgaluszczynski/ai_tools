from shop.catalog import all_products


def get_products(query):
    """GET /products -- returns every product."""
    return {"items": all_products()}
