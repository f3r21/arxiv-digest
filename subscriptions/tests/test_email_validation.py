"""Unit tests for email MX deliverability, disposable domains, and test-env flags."""

import logging
from types import SimpleNamespace

import dns.exception
import dns.resolver

import main


class _FakeMXRecord:
    def __init__(self, exchange: str, preference: int = 10):
        self.exchange = exchange
        self.preference = preference


class _FakeResolver:
    def __init__(self, behavior):
        self._behavior = behavior

    def resolve(self, domain: str, rdtype: str):
        return self._behavior(domain, rdtype)


def test_valid_mx_accepted(monkeypatch):
    monkeypatch.setenv("EMAIL_CHECK_DELIVERABILITY", "1")
    monkeypatch.setenv("EMAIL_TEST_ENV", "0")
    resolver = _FakeResolver(
        lambda d, r: [_FakeMXRecord("mx.real-domain.org.")] if r == "MX" else []
    )
    monkeypatch.setattr(main, "_get_dns_resolver", lambda: resolver)

    email_norm, err = main._validate_email_address("User@Real-Domain.org")
    assert err is None
    assert email_norm == "user@real-domain.org"


def test_nxdomain_rejected(monkeypatch):
    monkeypatch.setenv("EMAIL_CHECK_DELIVERABILITY", "1")
    monkeypatch.setenv("EMAIL_TEST_ENV", "0")

    def raise_nxdomain(_domain, _rdtype):
        raise dns.resolver.NXDOMAIN()

    monkeypatch.setattr(main, "_get_dns_resolver", lambda: _FakeResolver(raise_nxdomain))

    email_norm, err = main._validate_email_address("user@nonexistent-invalid-domain.org")
    assert email_norm is None
    assert err is not None
    assert err[0] == "invalid_email"


def test_no_mx_or_a_rejected(monkeypatch):
    monkeypatch.setenv("EMAIL_CHECK_DELIVERABILITY", "1")
    monkeypatch.setenv("EMAIL_TEST_ENV", "0")

    def raise_no_answer(_domain, _rdtype):
        raise dns.resolver.NoAnswer()

    monkeypatch.setattr(main, "_get_dns_resolver", lambda: _FakeResolver(raise_no_answer))

    email_norm, err = main._validate_email_address("user@nomx-domain.org")
    assert email_norm is None
    assert err is not None
    assert err[0] == "invalid_email"


def test_dns_timeout_allowed_with_warn(monkeypatch, caplog):
    monkeypatch.setenv("EMAIL_CHECK_DELIVERABILITY", "1")
    monkeypatch.setenv("EMAIL_TEST_ENV", "0")

    def raise_timeout(_domain, _rdtype):
        raise dns.exception.Timeout()

    monkeypatch.setattr(main, "_get_dns_resolver", lambda: _FakeResolver(raise_timeout))

    with caplog.at_level(logging.WARNING, logger="subscriptions"):
        email_norm, err = main._validate_email_address("user@slow-dns-domain.org")

    assert err is None
    assert email_norm == "user@slow-dns-domain.org"
    assert any("WARN:" in rec.message for rec in caplog.records)


def test_dns_nonameservers_allowed_with_warn(monkeypatch, caplog):
    monkeypatch.setenv("EMAIL_CHECK_DELIVERABILITY", "1")
    monkeypatch.setenv("EMAIL_TEST_ENV", "0")

    def raise_no_ns(_domain, _rdtype):
        raise dns.resolver.NoNameservers()

    monkeypatch.setattr(main, "_get_dns_resolver", lambda: _FakeResolver(raise_no_ns))

    with caplog.at_level(logging.WARNING, logger="subscriptions"):
        email_norm, err = main._validate_email_address("user@flaky-ns-domain.org")

    assert err is None
    assert email_norm == "user@flaky-ns-domain.org"
    assert any("WARN:" in rec.message for rec in caplog.records)


def test_disposable_pkg_blocklist_rejected(monkeypatch):
    monkeypatch.setenv("EMAIL_CHECK_DELIVERABILITY", "0")
    monkeypatch.setenv("EMAIL_TEST_ENV", "1")
    monkeypatch.setattr(main, "_DISPOSABLE_PKG_BLOCKLIST", frozenset({"trashmail.test"}))

    email_norm, err = main._validate_email_address("bot@trashmail.test")
    assert email_norm is None
    assert err is not None
    assert err[0] == "disposable_domain"


def test_email_test_env_zero_rejects_example_com(monkeypatch):
    monkeypatch.setenv("EMAIL_CHECK_DELIVERABILITY", "1")
    monkeypatch.setenv("EMAIL_TEST_ENV", "0")
    monkeypatch.setattr(main, "_get_dns_resolver", lambda: _FakeResolver(lambda *_: []))

    email_norm, err = main._validate_email_address("alice@example.com")
    assert email_norm is None
    assert err is not None
    assert err[0] == "invalid_email"
