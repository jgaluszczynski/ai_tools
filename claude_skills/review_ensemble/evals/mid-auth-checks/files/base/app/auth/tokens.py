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


def authenticate(token_str: str) -> User:
    tok = TOKENS.get(token_str)
    if tok is None:
        raise AuthError("unknown token")
    if tok.expires_at < time.time():
        raise AuthError("token expired")
    return tok.user


def require_role(user: User, role: str) -> None:
    if not user.is_active:
        raise AuthError("inactive user")
    if role not in user.roles:
        raise AuthError(f"missing role {role}")
