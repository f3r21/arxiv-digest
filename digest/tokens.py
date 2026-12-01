"""Signed subscriber links for digest footers and headers.

Uses the same SUBSCRIPTIONS_SECRET and salts ('manage', 'unsubscribe') as
subscriptions/tokens.py and listener/tokens.py.
"""

import os

from itsdangerous import URLSafeTimedSerializer

SECRET = os.environ.get("SUBSCRIPTIONS_SECRET", "").strip()
if not SECRET:
    raise RuntimeError("SUBSCRIPTIONS_SECRET no esta seteado")

PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")


class SubscriberLinks:
    """Builds signed manage and unsubscribe URLs for a subscriber."""

    def __init__(self, secret: str, public_base_url: str) -> None:
        if not secret or not secret.strip():
            raise RuntimeError("SUBSCRIPTIONS_SECRET no esta seteado")
        self._base_url = public_base_url.rstrip("/")
        self._manage = URLSafeTimedSerializer(secret, salt="manage")
        self._unsubscribe = URLSafeTimedSerializer(secret, salt="unsubscribe")

    def manage_url(self, subscriber_id: int) -> str:
        token = self._manage.dumps(int(subscriber_id))
        return f"{self._base_url}/manage?token={token}"

    def unsubscribe_url(self, subscriber_id: int) -> str:
        token = self._unsubscribe.dumps(int(subscriber_id))
        return f"{self._base_url}/unsubscribe?token={token}"


def build_manage_url(subscriber_id: int) -> str:
    """Signed /manage URL using module-level config."""
    return SubscriberLinks(SECRET, PUBLIC_BASE_URL).manage_url(subscriber_id)


def build_unsubscribe_url(subscriber_id: int) -> str:
    """Signed /unsubscribe URL using module-level config."""
    return SubscriberLinks(SECRET, PUBLIC_BASE_URL).unsubscribe_url(subscriber_id)
