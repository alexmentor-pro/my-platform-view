"""Outgoing e-mail.

Two ways out, picked by the settings: Yandex Cloud Postbox over HTTPS (POSTBOX_KEY_ID and
POSTBOX_SECRET_KEY; the production server's SMTP ports are closed) or any SMTP server
(SMTP_HOST). With neither, letters are only logged (development).

A failed letter never breaks the request. The log gets the reason, never the letter itself:
it holds a sign-in link.
"""

import asyncio
import hashlib
import hmac
import json
import logging
import smtplib
import ssl
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from urllib.parse import urlsplit

import httpx

from app.core.config import get_settings
from app.core.s3 import signing_key

log = logging.getLogger("mail")

TIMEOUT = 20  # seconds, both ways
POSTBOX_PATH = "/v2/email/outbound-emails"


class MailError(Exception):
    """The mail service refused the letter; the text is safe to log."""


def _postbox_on() -> bool:
    s = get_settings()
    return bool(s.postbox_key_id and s.postbox_secret_key)


def mail_enabled() -> bool:
    """Do letters really go out?"""
    return _postbox_on() or bool(get_settings().smtp_host)


def _send_smtp(msg: EmailMessage) -> None:
    s = get_settings()
    if s.smtp_ssl:
        with smtplib.SMTP_SSL(
            s.smtp_host, s.smtp_port, context=ssl.create_default_context(), timeout=TIMEOUT
        ) as c:
            if s.smtp_user:
                c.login(s.smtp_user, s.smtp_password)
            c.send_message(msg)
    else:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=TIMEOUT) as c:
            c.starttls(context=ssl.create_default_context())
            if s.smtp_user:
                c.login(s.smtp_user, s.smtp_password)
            c.send_message(msg)


def _postbox_headers(host: str, body: bytes, now: datetime) -> dict[str, str]:
    """AWS Signature V4 in the Authorization header: Postbox speaks the Amazon SES v2 API."""
    s = get_settings()
    amz_date, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    signed = {"content-type": "application/json", "host": host, "x-amz-date": amz_date}
    names = ";".join(signed)
    lines = "".join(f"{k}:{v}\n" for k, v in signed.items())
    canonical = "\n".join(["POST", POSTBOX_PATH, "", lines, names, hashlib.sha256(body).hexdigest()])
    scope = f"{day}/{s.postbox_region}/ses/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    key = signing_key(s.postbox_secret_key, day, s.postbox_region, "ses")
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    return {
        "Content-Type": signed["content-type"],
        "X-Amz-Date": amz_date,
        "Authorization": f"AWS4-HMAC-SHA256 Credential={s.postbox_key_id}/{scope}, "
        f"SignedHeaders={names}, Signature={signature}",
    }


def _http() -> httpx.AsyncClient:  # tests replace it: no real letters
    return httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False)


async def _send_postbox(sender: str, to: str, subject: str, text: str) -> None:
    url = get_settings().postbox_endpoint.rstrip("/") + POSTBOX_PATH
    letter = {
        "FromEmailAddress": sender,
        "Destination": {"ToAddresses": [to]},
        "Content": {
            "Simple": {
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {"Text": {"Data": text, "Charset": "UTF-8"}},
            }
        },
    }
    body = json.dumps(letter).encode()
    async with _http() as c:
        r = await c.post(
            url, content=body, headers=_postbox_headers(urlsplit(url).netloc, body, datetime.now(UTC))
        )
    if r.status_code != 200:
        try:
            answer = r.json()
            code = str(answer.get("Code") or answer.get("code") or "")[:80]
        except (ValueError, AttributeError):
            code = ""
        # the service's own message is left out: it may quote the request
        raise MailError(f"Postbox answered HTTP {r.status_code} {code}".strip())


async def send_mail(to: str, subject: str, text: str) -> bool:
    """Returns True if handed to the mail service, False if only logged or refused."""
    s = get_settings()
    sender = formataddr(parseaddr(s.mail_from))
    if not mail_enabled():
        if s.is_prod:
            log.warning("Mail is not configured; letter to %s NOT sent", to)
        else:
            log.info("DEV MAIL to %s | %s\n%s", to, subject, text)
        return False
    try:
        if _postbox_on():
            await _send_postbox(sender, to, subject, text)
        else:
            msg = EmailMessage()
            msg["From"] = sender
            msg["To"] = to
            msg["Subject"] = subject
            msg.set_content(text)
            await asyncio.to_thread(_send_smtp, msg)
        return True
    except Exception as e:  # never break the request because of mail
        why = str(e) if isinstance(e, MailError) else type(e).__name__
        log.error("Failed to send mail to %s: %s", to, why)
        return False
