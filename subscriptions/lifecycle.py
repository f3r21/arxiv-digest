"""Deep module for subscription lifecycle domain logic.

Centralizes preference validation (shared by /subscribe and /manage),
double opt-in confirmation preparation & delivery, confirmation, preference
updates, hard-delete unsubscription, and "this wasn't me" suppression.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from db import SendDecision, Subscriber

logger = logging.getLogger("subscriptions")

MAX_CATEGORIES = 20
MAX_KEYWORDS = 30
MAX_KEYWORD_LEN = 60
MIN_PAPERS = 1
MAX_PAPERS = 30
DEFAULT_MAX_PAPERS = 8


@dataclass(frozen=True)
class ValidatedPreferences:
    categories: list[str]
    keywords: list[str]
    max_papers: int


@dataclass(frozen=True)
class PreferenceError:
    error_code: Literal["no_categories", "too_many_categories"]
    detail: str
    form_error: str
    valid_categories: list[str]
    max_papers: int


@dataclass(frozen=True)
class SubscribeRequestResult:
    decision: SendDecision
    payload: dict[str, Any]
    valid_categories: list[str]


@dataclass(frozen=True)
class ConfirmResult:
    status: Literal["ok", "invalid_or_expired"]
    subscriber: Subscriber | None = None
    manage_url: str | None = None


@dataclass(frozen=True)
class ManagedSubscriber:
    subscriber: Subscriber
    unsubscribe_url: str


@dataclass(frozen=True)
class UpdatePrefsResult:
    status: Literal["updated", "invalid_or_gone", "invalid_preferences"]
    error: PreferenceError | None = None
    subscriber: Subscriber | None = None
    unsubscribe_url: str | None = None


@dataclass(frozen=True)
class UnsubscribeResult:
    status: Literal["purged", "invalid_or_gone"]
    subscriber_id: int | None = None


@dataclass(frozen=True)
class NotMeResult:
    status: Literal["suppressed", "invalid"]
    cancelled_pending: int = 0


class SubscriptionStore(Protocol):
    def prune_expired_pending(self, ttl_hours: int) -> int: ...
    def reserve_confirmation_send(
        self, recipient_hmac: str, daily_cap: int
    ) -> SendDecision: ...
    def store_pending(self, token_hash: str, email: str, payload: dict) -> None: ...
    def delete_pending_by_hash(self, token_hash: str) -> bool: ...
    def release_confirmation_send(self, send_id: int) -> None: ...
    def pop_pending(self, token_hash: str) -> dict | None: ...
    def insert_subscriber(
        self,
        email: str,
        categories: list[str],
        keywords: list[str],
        max_papers: int,
        source: str = "web",
    ) -> int: ...
    def get_subscriber_by_id(self, subscriber_id: int) -> Subscriber | None: ...
    def update_subscription_for(
        self,
        subscriber_id: int,
        categories: list[str],
        keywords: list[str],
        max_papers: int,
    ) -> bool: ...
    def purge_subscriber(self, subscriber_id: int) -> bool: ...
    def suppress_confirmations(self, recipient_hmac: str) -> None: ...
    def delete_pending_for_email(self, email: str) -> int: ...


class TokenCodec(Protocol):
    def make_confirm_token(self, email: str) -> str: ...
    def read_confirm_token(self, token: str) -> str | None: ...
    def hash_token(self, token: str) -> str: ...
    def email_hmac(self, email: str) -> str: ...
    def make_unsubscribe_token(self, subscriber_id: int) -> str: ...
    def read_unsubscribe_token(self, token: str) -> int | None: ...
    def make_manage_token(self, subscriber_id: int) -> str: ...
    def read_manage_token(self, token: str) -> int | None: ...
    def read_not_me_token(self, token: str) -> str | None: ...


def parse_keywords(raw: str) -> list[str]:
    """Parse comma-separated keywords, trimmed and capped."""
    if not raw:
        return []
    out: list[str] = []
    for item in raw.split(","):
        cleaned = item.strip()
        if cleaned:
            out.append(cleaned[:MAX_KEYWORD_LEN])
        if len(out) >= MAX_KEYWORDS:
            break
    return out


def clamp_max_papers(raw: int) -> int:
    return max(MIN_PAPERS, min(int(raw), MAX_PAPERS))


def validate_preferences(
    raw_categories: list[str],
    raw_keywords: str,
    raw_max_papers: int,
    *,
    validate_codes: Callable[[list[str]], list[str]],
    for_manage: bool = False,
) -> ValidatedPreferences | PreferenceError:
    """Single source of truth for category/keyword/cap validation."""
    valid_cats = validate_codes(raw_categories)
    max_p = clamp_max_papers(raw_max_papers)
    if not valid_cats:
        form_msg = (
            "Keep at least one arXiv category selected — "
            "or use the unsubscribe link below to cancel."
            if for_manage
            else "Pick at least one arXiv category so we know what to send you."
        )
        return PreferenceError(
            error_code="no_categories",
            detail="elige al menos una categoria valida",
            form_error=form_msg,
            valid_categories=valid_cats,
            max_papers=max_p,
        )
    if len(valid_cats) > MAX_CATEGORIES:
        return PreferenceError(
            error_code="too_many_categories",
            detail=f"maximo {MAX_CATEGORIES} categorias",
            form_error=(
                f"Choose up to {MAX_CATEGORIES} categories "
                f"(you have {len(valid_cats)} selected)."
            ),
            valid_categories=valid_cats,
            max_papers=max_p,
        )
    return ValidatedPreferences(
        categories=valid_cats,
        keywords=parse_keywords(raw_keywords),
        max_papers=max_p,
    )


class SubscriptionLifecycle:
    """Orchestrates subscribe -> confirm -> manage -> unsubscribe transitions."""

    def __init__(
        self,
        *,
        store: SubscriptionStore,
        token_codec: TokenCodec,
        category_validator: Callable[[list[str]], list[str]],
        send_confirmation_fn: Callable[[str, str, list[str]], None],
        confirm_daily_cap: int,
        confirm_ttl_hours: int,
        public_base_url: str,
    ) -> None:
        self._store = store
        self._tokens = token_codec
        self._validate_codes = category_validator
        self._send_confirmation = send_confirmation_fn
        self._confirm_daily_cap = confirm_daily_cap
        self._confirm_ttl_hours = confirm_ttl_hours
        self._public_base_url = public_base_url.rstrip("/")

    def validate(
        self,
        raw_categories: list[str],
        raw_keywords: str,
        raw_max_papers: int,
        *,
        for_manage: bool = False,
    ) -> ValidatedPreferences | PreferenceError:
        return validate_preferences(
            raw_categories,
            raw_keywords,
            raw_max_papers,
            validate_codes=self._validate_codes,
            for_manage=for_manage,
        )

    def prepare_subscription(
        self, email_norm: str, prefs: ValidatedPreferences
    ) -> SubscribeRequestResult:
        payload = {
            "categories": prefs.categories,
            "keywords": prefs.keywords,
            "max_papers": prefs.max_papers,
        }
        self._store.prune_expired_pending(self._confirm_ttl_hours)
        decision = self._store.reserve_confirmation_send(
            self._tokens.email_hmac(email_norm),
            daily_cap=self._confirm_daily_cap,
        )
        return SubscribeRequestResult(
            decision=decision,
            payload=payload,
            valid_categories=prefs.categories,
        )

    def deliver_confirmation(
        self,
        email_norm: str,
        payload: dict[str, Any],
        categories: list[str],
        send_id: int | None,
    ) -> None:
        """Store pending row and send confirmation email, rolling back on SMTP failure."""
        token_hash: str | None = None
        try:
            token = self._tokens.make_confirm_token(email_norm)
            h = self._tokens.hash_token(token)
            self._store.store_pending(h, email_norm, payload)
            token_hash = h
            self._send_confirmation(email_norm, token, categories)
        except Exception as exc:
            if token_hash is not None:
                try:
                    self._store.delete_pending_by_hash(token_hash)
                except Exception as cleanup_exc:
                    logger.warning(
                        "WARN: pending confirmation cleanup failed: %s", cleanup_exc
                    )
            if send_id is not None:
                try:
                    self._store.release_confirmation_send(send_id)
                except Exception as release_exc:
                    logger.warning(
                        "WARN: confirmation send release failed: %s", release_exc
                    )
            reason = str(exc).replace(email_norm, "<redacted>")
            logger.error("ERROR: confirmation email send failed: %s", reason)

    def confirm_subscription(self, token: str) -> ConfirmResult:
        email = self._tokens.read_confirm_token(token)
        if not email:
            return ConfirmResult(status="invalid_or_expired")
        pending = self._store.pop_pending(self._tokens.hash_token(token))
        if pending is None:
            return ConfirmResult(status="invalid_or_expired")
        pending_email = str(pending.get("email") or "").strip().lower()
        if pending_email != email.strip().lower():
            return ConfirmResult(status="invalid_or_expired")
        payload = pending["payload"]
        sub_id = self._store.insert_subscriber(
            email=email,
            categories=list(payload.get("categories") or []),
            keywords=list(payload.get("keywords") or []),
            max_papers=int(payload.get("max_papers") or DEFAULT_MAX_PAPERS),
            source="web",
        )
        logger.info("RESULT: confirm OK id=%d", sub_id)
        manage_url = (
            f"{self._public_base_url}/manage?token="
            f"{self._tokens.make_manage_token(sub_id)}"
        )
        subscriber = self._store.get_subscriber_by_id(sub_id)
        return ConfirmResult(
            status="ok",
            subscriber=subscriber,
            manage_url=manage_url,
        )

    def get_managed_subscriber(self, token: str) -> ManagedSubscriber | None:
        sub_id = self._tokens.read_manage_token(token)
        if sub_id is None:
            return None
        sub = self._store.get_subscriber_by_id(sub_id)
        if sub is None:
            return None
        unsub_token = self._tokens.make_unsubscribe_token(sub_id)
        return ManagedSubscriber(
            subscriber=sub,
            unsubscribe_url=f"{self._public_base_url}/unsubscribe?token={unsub_token}",
        )

    def update_preferences(
        self,
        token: str,
        raw_categories: list[str],
        raw_keywords: str,
        raw_max_papers: int | None = None,
    ) -> UpdatePrefsResult:
        managed = self.get_managed_subscriber(token)
        if managed is None:
            return UpdatePrefsResult(status="invalid_or_gone")
        effective_max = (
            managed.subscriber.max_papers if raw_max_papers is None else raw_max_papers
        )
        validated = self.validate(
            raw_categories, raw_keywords, effective_max, for_manage=True
        )
        if isinstance(validated, PreferenceError):
            return UpdatePrefsResult(
                status="invalid_preferences",
                error=validated,
                subscriber=managed.subscriber,
                unsubscribe_url=managed.unsubscribe_url,
            )
        updated = self._store.update_subscription_for(
            managed.subscriber.id,
            validated.categories,
            validated.keywords,
            validated.max_papers,
        )
        if not updated:
            return UpdatePrefsResult(status="invalid_or_gone")
        logger.info(
            "RESULT: manage update id=%d cats=%s kws=%s max=%d",
            managed.subscriber.id,
            validated.categories,
            validated.keywords,
            validated.max_papers,
        )
        return UpdatePrefsResult(status="updated", subscriber=managed.subscriber)

    def get_unsubscribe_target(self, token: str) -> Subscriber | None:
        sub_id = self._tokens.read_unsubscribe_token(token)
        if sub_id is None:
            return None
        return self._store.get_subscriber_by_id(sub_id)

    def unsubscribe(self, token: str) -> UnsubscribeResult:
        sub_id = self._tokens.read_unsubscribe_token(token)
        if sub_id is None or not self._store.purge_subscriber(sub_id):
            return UnsubscribeResult(status="invalid_or_gone")
        logger.info("RESULT: unsubscribed and purged id=%d", sub_id)
        return UnsubscribeResult(status="purged", subscriber_id=sub_id)

    def verify_not_me(self, token: str) -> bool:
        return self._tokens.read_not_me_token(token) is not None

    def suppress_not_me(self, token: str) -> NotMeResult:
        email = self._tokens.read_not_me_token(token)
        if email is None:
            return NotMeResult(status="invalid")
        self._store.suppress_confirmations(self._tokens.email_hmac(email))
        cancelled = self._store.delete_pending_for_email(email)
        logger.info("RESULT: not-me suppression stored; pending cancelled=%d", cancelled)
        return NotMeResult(status="suppressed", cancelled_pending=cancelled)
