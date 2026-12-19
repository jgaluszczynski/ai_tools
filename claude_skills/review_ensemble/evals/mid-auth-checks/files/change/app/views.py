from app.auth.tokens import authenticate, require_role


def delete_account(headers, account_id):
    """DELETE /accounts/<id> -- admin only."""
    user = authenticate(headers["Authorization"].removeprefix("Bearer "))
    require_role(user, "admin")
    return {"deleted": account_id}
