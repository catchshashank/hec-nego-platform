import hmac

from fastapi import Header, HTTPException, status

from .config import get_settings


def require_service_token(x_service_token: str = Header(default="")) -> None:
    """Agent and researcher endpoints need the shared service token."""
    if not hmac.compare_digest(x_service_token, get_settings().service_token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid service token")
