import base64
import json
import time
from typing import Optional

from pyrelay.nostr.event import EventKind, NostrEvent, NostrTag
from pyrelay.nostr.event_builder import EventBuilder


def encode_auth_event(event: NostrEvent) -> str:
    raw = json.dumps(event.dict()).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def nip98_event(
    builder: EventBuilder,
    *,
    url: str,
    method: str,
    payload: Optional[str] = None,
    created_at: Optional[int] = None,
) -> NostrEvent:
    tags = [
        NostrTag("u", url, []),
        NostrTag("method", method, []),
    ]
    if payload is not None:
        tags.append(NostrTag("payload", payload, []))

    return builder.create_event(
        "",
        kind=EventKind.HttpAuth,
        tags=tags,
        created_at=created_at,
    )


def nip98_header(
    builder: EventBuilder,
    *,
    url: str,
    method: str,
    payload: Optional[str] = None,
    created_at: Optional[int] = None,
) -> dict[str, str]:
    event = nip98_event(
        builder,
        url=url,
        method=method,
        payload=payload,
        created_at=created_at,
    )
    return {"Authorization": f"Nostr {encode_auth_event(event)}"}


def blossom_auth_event(
    builder: EventBuilder,
    *,
    action: str,
    blob_hash: Optional[str] = None,
    expiration: Optional[int] = None,
    server: Optional[str] = None,
    created_at: Optional[int] = None,
) -> NostrEvent:
    now = int(time.time()) if created_at is None else created_at
    tags = [
        NostrTag("t", action, []),
        NostrTag("expiration", str(expiration or now + 600), []),
    ]
    if blob_hash is not None:
        tags.append(NostrTag("x", blob_hash, []))
    if server is not None:
        tags.append(NostrTag("server", server, []))

    return builder.create_event(
        f"Blossom {action}",
        kind=EventKind.BlossomAuth,
        tags=tags,
        created_at=now,
    )


def blossom_auth_header(builder: EventBuilder, **kwargs) -> dict[str, str]:
    event = blossom_auth_event(builder, **kwargs)
    return {"Authorization": f"Nostr {encode_auth_event(event)}"}
