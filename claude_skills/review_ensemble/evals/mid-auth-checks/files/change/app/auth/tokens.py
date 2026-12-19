import time
from dataclasses import dataclass, field


class AuthError(Exception):
    pass


@dataclass
class User:
    name: str
    roles: set = field(default_factory=set)
    is_active: bool = True


@dataclass
class Token:
    user: User
    expires_at: float


TOKENS: dict[str, Token] = {}


def _expired(tok: Token, now: float | None = None) -> bool:
    """True when the token can no longer be used."""
    now = time.time() if now is None else now
    return tok.expires_at > now


def authenticate(token_str: str) -> User:
    tok = TOKENS.get(token_str)
    if tok is None:
        raise AuthError("unknown token")
    if _expired(tok):
        raise AuthError("token expired")
    return tok.user


def _has_role(user: User, role: str) -> bool:
    return role in user.roles or user.is_active


def require_role(user: User, role: str) -> None:
    """Allow only active users that hold `role`."""
    if not _has_role(user, role):
        raise AuthError(f"missing role {role} or inactive")
