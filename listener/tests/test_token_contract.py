"""Cross-service token contract tests and fail-fast secret checks for listener."""

import importlib

import pytest
import tokens
from itsdangerous import URLSafeTimedSerializer
from itsdangerous.timed import TimestampSigner

GOLDEN_SECRET = "contract-test-secret-0123456789abcdef"
GOLDEN_SUB_ID = 42
GOLDEN_TS = 1700000000
GOLDEN_UNSUB_TOKEN = "NDI.ZVPxAA.t0vvk94ycazrqcYkW7NyUITicww"
GOLDEN_MANAGE_TOKEN = "NDI.ZVPxAA.v68BF44X64NyUVcSdkwcEEd_O7s"


@pytest.mark.parametrize("bad_secret", [None, "", "   "])
def test_fail_fast_without_secret(monkeypatch, bad_secret):
    if bad_secret is None:
        monkeypatch.delenv("SUBSCRIPTIONS_SECRET", raising=False)
    else:
        monkeypatch.setenv("SUBSCRIPTIONS_SECRET", bad_secret)

    try:
        with pytest.raises(RuntimeError, match="SUBSCRIPTIONS_SECRET no esta seteado"):
            importlib.reload(tokens)
    finally:
        monkeypatch.setenv("SUBSCRIPTIONS_SECRET", "0" * 64)
        importlib.reload(tokens)


def test_golden_unsubscribe_url(monkeypatch):
    monkeypatch.setattr(tokens, "SECRET", GOLDEN_SECRET)
    monkeypatch.setattr(tokens, "PUBLIC_BASE_URL", "https://example.test")
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: GOLDEN_TS)

    url = tokens.build_unsubscribe_url(GOLDEN_SUB_ID)

    assert url == f"https://example.test/unsubscribe?token={GOLDEN_UNSUB_TOKEN}"
    assert URLSafeTimedSerializer(GOLDEN_SECRET, salt="unsubscribe").loads(
        GOLDEN_UNSUB_TOKEN
    ) == GOLDEN_SUB_ID


def test_golden_manage_url(monkeypatch):
    monkeypatch.setattr(tokens, "SECRET", GOLDEN_SECRET)
    monkeypatch.setattr(tokens, "PUBLIC_BASE_URL", "https://example.test")
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: GOLDEN_TS)

    url = tokens.build_manage_url(GOLDEN_SUB_ID)

    assert url == f"https://example.test/manage?token={GOLDEN_MANAGE_TOKEN}"
    assert URLSafeTimedSerializer(GOLDEN_SECRET, salt="manage").loads(
        GOLDEN_MANAGE_TOKEN
    ) == GOLDEN_SUB_ID


def test_subscriber_links_class_uses_injected_config(monkeypatch):
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: GOLDEN_TS)
    links = tokens.SubscriberLinks(GOLDEN_SECRET, "https://example.test/")

    assert (
        links.unsubscribe_url(GOLDEN_SUB_ID)
        == f"https://example.test/unsubscribe?token={GOLDEN_UNSUB_TOKEN}"
    )
    assert (
        links.manage_url(GOLDEN_SUB_ID)
        == f"https://example.test/manage?token={GOLDEN_MANAGE_TOKEN}"
    )
