import base64
import binascii
import json
import time
from dataclasses import dataclass
from typing import Optional

from pyrelay.nostr.event import EventKind, NostrEvent

NIP98_KIND = 27235
MAX_CLOCK_SKEW = 60


class Nip98Error(Exception):
    """Raised when an Authorization header cannot be authenticated."""

    def __init__(self, reason: str, status: int = 401) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass(frozen=True)
class Nip98Auth:
    event: NostrEvent
    pubkey: str
    payload: Optional[str] = None


def parse_authorization_header(header: str) -> NostrEvent:
    """
    Decode and verify the NIP-98 / BUD-11 ``Authorization: Nostr ...`` header.

    Both base64url without padding (BUD-11) and regular base64 (NIP-98) are
    accepted.
    """
    scheme, separator, token = header.partition(" ")
    if not separator or scheme.lower() != "nostr" or not token.strip():
        raise Nip98Error("expected Authorization: Nostr <base64-event>")

    token = token.strip()
    padded = token + "=" * (-len(token) % 4)

    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (ValueError, binascii.Error):
        try:
            raw = base64.b64decode(padded.encode("ascii"), validate=True)
        except (ValueError, binascii.Error) as exc:
            raise Nip98Error("authorization event is not valid base64") from exc

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Nip98Error("authorization event is not valid JSON") from exc

    if not isinstance(data, dict):
        raise Nip98Error("authorization event must be a JSON object")

    try:
        event = NostrEvent.deserialize(event=data)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise Nip98Error("authorization event is malformed") from exc

    try:
        signature_ok = event.verify()
    except (ValueError, TypeError):
        signature_ok = False

    if not signature_ok:
        raise Nip98Error("authorization event signature is invalid")

    return event


def validate_nip98(
    event: NostrEvent,
    *,
    url: str,
    method: str,
    now: Optional[int] = None,
) -> Nip98Auth:
    """Validate a kind 27235 event against the exact request URL and method."""
    if event.kind != EventKind.HttpAuth:
        raise Nip98Error("expected a NIP-98 kind 27235 event")

    try:
        signature_ok = event.verify()
    except (ValueError, TypeError):
        signature_ok = False
    if not signature_ok:
        raise Nip98Error("authorization event signature is invalid")

    now = int(time.time()) if now is None else now
    if abs(now - event.created_at) > MAX_CLOCK_SKEW:
        raise Nip98Error("authorization event timestamp is outside the allowed window")

    request_url = event.get_first_tag_value("u")
    if request_url is None or request_url != url:
        raise Nip98Error("authorization event URL does not match the request")

    request_method = event.get_first_tag_value("method")
    if request_method is None or request_method.upper() != method.upper():
        raise Nip98Error("authorization event method does not match the request")

    payload = event.get_first_tag_value("payload")
    if payload is not None:
        payload = payload.lower()
        if len(payload) != 64 or any(
            char not in "0123456789abcdef" for char in payload
        ):
            raise Nip98Error("authorization payload tag is not a sha256 hex string")

    return Nip98Auth(event=event, pubkey=event.pubkey, payload=payload)
