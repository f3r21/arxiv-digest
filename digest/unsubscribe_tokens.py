"""Firma de tokens de unsubscribe (debe usar el MISMO secret que subscriptions)."""

import os

from itsdangerous import URLSafeTimedSerializer

SECRET = os.environ.get("SUBSCRIPTIONS_SECRET", "").strip()
if not SECRET:
    raise RuntimeError("SUBSCRIPTIONS_SECRET no esta seteado")

PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")


def build_unsubscribe_url(subscriber_id: int) -> str:
    """URL HTTPS firmada para incluir en cada digest enviado."""
    serializer = URLSafeTimedSerializer(SECRET, salt="unsubscribe")
    token = serializer.dumps(int(subscriber_id))
    return f"{PUBLIC_BASE_URL}/unsubscribe?token={token}"
