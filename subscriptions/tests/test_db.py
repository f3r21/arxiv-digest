"""Operaciones del repo de suscriptores."""

import pytest

import db


def test_insert_and_lookup():
    sub_id = db.insert_subscriber(
        email="Alice@Example.com",
        categories=["cs.DC", "cs.AI"],
        keywords=["kubernetes"],
        max_papers=10,
        source="web",
    )
    assert sub_id > 0
    sub = db.find_by_email("alice@example.com")
    assert sub is not None
    assert sub.id == sub_id
    assert sub.email == "alice@example.com"
    assert sub.categories == ["cs.DC", "cs.AI"]
    assert sub.keywords == ["kubernetes"]
    assert sub.max_papers == 10


def test_find_by_email_case_insensitive():
    db.insert_subscriber("a@b.com", ["cs.DC"], [], 15)
    assert db.find_by_email("a@b.com") is not None
    assert db.find_by_email("A@B.COM") is not None
    assert db.find_by_email("  a@b.com  ") is not None


def test_insert_same_email_upserts():
    sub_id_1 = db.insert_subscriber("x@y.com", ["cs.DC"], [], 5)
    sub_id_2 = db.insert_subscriber("x@y.com", ["cs.AI"], ["nlp"], 20)
    assert sub_id_1 == sub_id_2
    sub = db.find_by_email("x@y.com")
    assert sub.categories == ["cs.AI"]
    assert sub.keywords == ["nlp"]
    assert sub.max_papers == 20


def test_purge_removes_from_active_list_and_lookups():
    sub_id = db.insert_subscriber("a@b.com", ["cs.DC"], [], 15)
    assert len(db.list_active()) == 1
    assert db.purge_subscriber(sub_id) is True
    assert db.list_active() == []
    assert db.find_by_email("a@b.com") is None
    assert db.get_subscriber_by_id(sub_id) is None
    assert db.update_subscription_for(sub_id, ["cs.AI"], [], 5) is False
    assert db.purge_subscriber(sub_id) is False


def test_resubscribe_after_purge_creates_a_new_record():
    sub_id = db.insert_subscriber("a@b.com", ["cs.DC"], ["old"], 15)
    db.purge_subscriber(sub_id)
    sub_id_2 = db.insert_subscriber("a@b.com", ["cs.AI"], [], 10)
    assert sub_id_2 != sub_id  # AUTOINCREMENT never reuses a purged id
    [sub] = db.list_active()
    assert (sub.categories, sub.keywords, sub.max_papers) == (["cs.AI"], [], 10)


def test_pending_confirmation_roundtrip():
    db.store_pending("hash1", "a@b.com", {"categories": ["cs.DC"]})
    popped = db.pop_pending("hash1")
    assert popped is not None
    assert popped["email"] == "a@b.com"
    assert popped["payload"]["categories"] == ["cs.DC"]
    # Una vez popped, ya no existe
    assert db.pop_pending("hash1") is None


def test_pop_missing_pending_returns_none():
    assert db.pop_pending("nope") is None


def test_find_by_email_and_get_by_id_populate_confirmed_at():
    sub_id = db.insert_subscriber("conf@example.com", ["cs.DC"], [], 10)
    by_email = db.find_by_email("conf@example.com")
    by_id = db.get_subscriber_by_id(sub_id)

    assert by_email is not None and by_id is not None
    assert by_email.confirmed_at is not None and len(by_email.confirmed_at) >= 10
    assert by_id.confirmed_at == by_email.confirmed_at


def test_delete_pending_by_hash_preserves_other_rows_for_same_email():
    db.store_pending("old-hash", "alice@example.com", {"categories": ["cs.DC"]})
    db.store_pending("failed-hash", "alice@example.com", {"categories": ["cs.AI"]})

    assert db.delete_pending_by_hash("failed-hash") is True
    assert db.delete_pending_by_hash("failed-hash") is False

    assert db.pop_pending("failed-hash") is None
    kept = db.pop_pending("old-hash")
    assert kept is not None
    assert kept["email"] == "alice@example.com"
    assert kept["payload"]["categories"] == ["cs.DC"]
