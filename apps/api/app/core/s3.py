"""Lesson videos in S3 (Timeweb S3, the same bucket as the backups, own prefix).

Big lesson files (MP4) live in the bucket under MEDIA_S3_PREFIX instead of the server's 40 GB
disk. The bucket stays private: the API checks who asks (app/core/media.py) and then streams
the object from S3 itself, passing the browser's Range on, so seeking works and nobody ever
gets an S3 address. Requests are signed with AWS Signature V4 (query form) — a few lines
of hmac, no SDK.

The backups (infra/backup) work only inside S3_PREFIX ("backups"): their sync and clean-up
cannot reach this prefix.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit

import httpx

from app.core.config import get_settings

_client: httpx.AsyncClient | None = None


def enabled() -> bool:
    s = get_settings()
    return bool(s.s3_bucket and s.s3_access_key and s.s3_secret_key and s.s3_endpoint)


def key_for(name: str) -> str:
    prefix = get_settings().media_s3_prefix.strip("/")
    return f"{prefix}/{name}" if prefix else name


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def signing_key(secret: str, day: str, region: str, service: str) -> bytes:
    """The AWS Signature V4 key of one day, region and service (Postbox signs the same way)."""
    k = _sign(f"AWS4{secret}".encode(), day)
    for part in (region, service, "aws4_request"):
        k = _sign(k, part)
    return k


def presign(method: str, key: str, expires: int = 60, now: datetime | None = None) -> str:
    """A path-style URL of the object, valid for `expires` seconds. Used only between the API
    and S3; it is never shown to a browser."""
    s = get_settings()
    now = now or datetime.now(UTC)
    amz_date, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    endpoint = s.s3_endpoint.rstrip("/")
    host = urlsplit(endpoint).netloc
    path = "/" + quote(f"{s.s3_bucket}/{key}", safe="/-_.~")
    scope = f"{day}/{s.s3_region}/s3/aws4_request"
    query = {
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{s.s3_access_key}/{scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(expires),
        "X-Amz-SignedHeaders": "host",
    }
    canonical_query = "&".join(
        f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, v in sorted(query.items())
    )
    canonical = "\n".join([method, path, canonical_query, f"host:{host}", "", "host", "UNSIGNED-PAYLOAD"])
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = signing_key(s.s3_secret_key, day, s.s3_region, "s3")
    signature = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    return f"{endpoint}{path}?{canonical_query}&X-Amz-Signature={signature}"


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=60.0), follow_redirects=False)
    return _client


async def open_object(name: str, method: str = "GET", range_header: str | None = None) -> httpx.Response:
    """Start reading media `name` from the bucket (the caller closes the response)."""
    headers = {"Range": range_header} if range_header else {}
    req = client().build_request(method, presign(method, key_for(name)), headers=headers)
    return await client().send(req, stream=True)
