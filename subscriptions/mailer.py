"""Mailer seam and SMTP adapter for the subscriptions service."""

import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Protocol, Self


@dataclass(frozen=True)
class SmtpConfig:
    """SMTP connection settings loaded once at startup."""

    host: str
    port: int
    user: str
    password: str
    use_tls: bool
    timeout_s: float = 15.0

    @classmethod
    def from_env(cls) -> Self:
        return cls(
            host=os.environ.get("SMTP_HOST", "mailhog"),
            port=int(os.environ.get("SMTP_PORT", "1025")),
            user=os.environ.get("SMTP_USER", ""),
            password=os.environ.get("SMTP_PASS", ""),
            use_tls=os.environ.get("SMTP_USE_TLS", "0") == "1",
        )


class Mailer(Protocol):
    """Outbound email transport."""

    def send(self, msg: EmailMessage) -> None: ...


class SmtpMailer:
    """Delivers EmailMessage instances over SMTP."""

    def __init__(self, config: SmtpConfig) -> None:
        self._config = config

    def send(self, msg: EmailMessage) -> None:
        cfg = self._config
        with smtplib.SMTP(cfg.host, cfg.port, timeout=cfg.timeout_s) as s:
            if cfg.use_tls:
                s.starttls(context=ssl.create_default_context())
            if cfg.user:
                s.login(cfg.user, cfg.password)
            s.send_message(msg)
