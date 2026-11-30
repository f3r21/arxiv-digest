"""Cross-service token contract tests against golden vectors."""

import importlib

import tokens
from itsdangerous import URLSafeTimedSerializer

GOLDEN_SECRET = "contract-test-secret-0123456789abcdef"
GOLDEN_SUB_ID = 42
GOLDEN_TS = 1700000000
GOLDEN_UNSUB_TOKEN = "NDI.ZVPxAA.t0vvk94ycazrqcYkW7NyUITicww"
GOLDEN_MANAGE_TOKEN = "NDI.ZVPxAA.v68BF44X64NyUVcSdkwcEEd_O7s"


def test_golden_tokens_match_serializers(monkeypatch):
    monkeypatch.setenv("SUBSCRIPTIONS_SECRET", GOLDEN_SECRET)
    reloaded = importlib.reload(tokens)
    try:
        assert reloaded.read_unsubscribe_token(GOLDEN_UNSUB_TOKEN) == GOLDEN_SUB_ID
        # Golden manage token was issued at GOLDEN_TS (2023-11-14);
        # with default 30d TTL it is expired.
        assert reloaded.read_manage_token(GOLDEN_MANAGE_TOKEN) is None

        # With a sufficiently large TTL, the signature itself is accepted for GOLDEN_SUB_ID.
        monkeypatch.setattr(reloaded, "MANAGE_TTL_DAYS", 10000)
        assert reloaded.read_manage_token(GOLDEN_MANAGE_TOKEN) == GOLDEN_SUB_ID

        # Also verify direct serializer compatibility at GOLDEN_TS.
        assert URLSafeTimedSerializer(GOLDEN_SECRET, salt="unsubscribe").loads(
            GOLDEN_UNSUB_TOKEN
        ) == GOLDEN_SUB_ID
        assert URLSafeTimedSerializer(GOLDEN_SECRET, salt="manage").loads(
            GOLDEN_MANAGE_TOKEN
        ) == GOLDEN_SUB_ID
    finally:
        monkeypatch.delenv("SUBSCRIPTIONS_SECRET", raising=False)
        monkeypatch.setenv("SUBSCRIPTIONS_SECRET", "0" * 64)
        importlib.reload(tokens)
