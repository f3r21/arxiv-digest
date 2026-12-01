"""Direct domain tests for lifecycle.SubscriptionLifecycle and archive_repo guards."""

import json

import archive_repo
import db
import tokens
from lifecycle import (
    MAX_KEYWORD_LEN,
    MAX_KEYWORDS,
    PreferenceError,
    SubscriptionLifecycle,
    ValidatedPreferences,
)


def _make_lifecycle(sent: list[tuple[str, str, list[str]]], *, fail_send: bool = False):
    def _send(email: str, token: str, cats: list[str]) -> None:
        if fail_send:
            raise OSError("SMTP down")
        sent.append((email, token, cats))

    def _validate(codes: list[str]) -> list[str]:
        return [c for c in codes if c in {"cs.AI", "cs.DC", "cs.LG"}]

    return SubscriptionLifecycle(
        store=db,
        token_codec=tokens,
        category_validator=_validate,
        send_confirmation_fn=_send,
        confirm_daily_cap=20,
        confirm_ttl_hours=48,
        public_base_url="https://example.test",
    )


def test_full_lifecycle_roundtrip_without_http():
    sent: list[tuple[str, str, list[str]]] = []
    lc = _make_lifecycle(sent)

    prefs = lc.validate(["cs.DC", "invalid.XX"], "rag, agents", 999)
    assert isinstance(prefs, ValidatedPreferences)
    assert prefs.categories == ["cs.DC"]
    assert prefs.keywords == ["rag", "agents"]
    assert prefs.max_papers == 30

    req = lc.prepare_subscription("alice@example.com", prefs)
    assert req.decision.allowed
    lc.deliver_confirmation(
        "alice@example.com", req.payload, req.valid_categories, req.decision.send_id
    )
    assert len(sent) == 1
    token = sent[0][1]

    confirmed = lc.confirm_subscription(token)
    assert confirmed.status == "ok"
    assert confirmed.subscriber is not None
    assert confirmed.subscriber.max_papers == 30
    assert confirmed.manage_url is not None

    manage_token = confirmed.manage_url.split("token=")[1]
    managed = lc.get_managed_subscriber(manage_token)
    assert managed is not None
    unsub_token = managed.unsubscribe_url.split("token=")[1]

    bad_update = lc.update_preferences(manage_token, [], "", 5)
    assert bad_update.status == "invalid_preferences"
    assert isinstance(bad_update.error, PreferenceError)
    assert bad_update.error.error_code == "no_categories"

    ok_update = lc.update_preferences(manage_token, ["cs.AI"], "llm", 0)
    assert ok_update.status == "updated"
    updated_sub = db.get_subscriber_by_id(confirmed.subscriber.id)
    assert updated_sub is not None
    assert updated_sub.categories == ["cs.AI"]
    assert updated_sub.max_papers == 1

    target = lc.get_unsubscribe_target(unsub_token)
    assert target is not None and target.email == "alice@example.com"
    unsub = lc.unsubscribe(unsub_token)
    assert unsub.status == "purged"
    assert db.get_subscriber_by_id(confirmed.subscriber.id) is None


def test_not_me_suppresses_future_confirmations_and_clears_pending():
    sent: list[tuple[str, str, list[str]]] = []
    lc = _make_lifecycle(sent)

    prefs = lc.validate(["cs.DC"], "", 8)
    assert isinstance(prefs, ValidatedPreferences)
    req = lc.prepare_subscription("bob@example.com", prefs)
    assert req.decision.allowed
    lc.deliver_confirmation(
        "bob@example.com", req.payload, req.valid_categories, req.decision.send_id
    )

    not_me_token = tokens.make_not_me_token("bob@example.com")
    assert lc.verify_not_me(not_me_token) is True
    res = lc.suppress_not_me(not_me_token)
    assert res.status == "suppressed"
    assert res.cancelled_pending == 1

    second = lc.prepare_subscription("bob@example.com", prefs)
    assert not second.decision.allowed
    assert second.decision.reason == "suppressed"


def test_keyword_limits_enforced():
    sent: list[tuple[str, str, list[str]]] = []
    lc = _make_lifecycle(sent)
    raw = ", ".join(["x" * 100 for _ in range(MAX_KEYWORDS + 5)])
    prefs = lc.validate(["cs.DC"], raw, 8)
    assert isinstance(prefs, ValidatedPreferences)
    assert len(prefs.keywords) == MAX_KEYWORDS
    assert all(len(k) == MAX_KEYWORD_LEN for k in prefs.keywords)


def test_archive_repo_blocks_path_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr(archive_repo, "ARCHIVE_DIR", tmp_path)
    ed_dir = tmp_path / "cs.AI"
    ed_dir.mkdir(parents=True)
    (ed_dir / "2026-11-30.json").write_text(
        json.dumps({"category": "cs.AI", "date": "2026-11-30", "issue": 1, "papers": []}),
        encoding="utf-8",
    )

    assert archive_repo.list_editions("../../etc") == []
    assert archive_repo.load_edition("../cs.AI", "2026-11-30") is None
    assert archive_repo.load_edition("cs.AI", "2026-11-30") is not None


def test_confirm_rejects_mismatched_pending_email():
    sent: list[tuple[str, str, list[str]]] = []
    lc = _make_lifecycle(sent)
    token = tokens.make_confirm_token("alice@example.com")
    db.store_pending(tokens.hash_token(token), "other@example.com", {"categories": ["cs.DC"]})

    res = lc.confirm_subscription(token)
    assert res.status == "invalid_or_expired"
    assert db.find_by_email("alice@example.com") is None
    assert db.find_by_email("other@example.com") is None
