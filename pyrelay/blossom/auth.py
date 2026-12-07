import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

from pyrelay.nip98 import Nip98Error, parse_authorization_header, validate_nip98
from pyrelay.nostr.event import EventKind, NostrEvent

BLOSSOM_AUTH_KIND = 24242


class AuthError(Exception):
    def __init__(self, reason: str, status: int = 401) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass(frozen=True)
class AuthResult:
    pubkey: str
    event: NostrEvent
    payload: Optional[str] = None
    scheme: str = "nip98"


def validate_blossom_token(
    event: NostrEvent,
    *,
    action: str,
    host: Optional[str],
    blob_hash: Optional[str] = None,
    now: Optional[int] = None,
) -> AuthResult:
    """Validate a BUD-11 kind 24242 authorization token."""
    if event.kind != EventKind.BlossomAuth:
        raise AuthError("expected a BUD-11 kind 24242 event")

    try:
        signature_ok = event.verify()
    except (ValueError, TypeError):
        signature_ok = False
    if not signature_ok:
        raise AuthError("authorization token signature is invalid")

    now = int(time.time()) if now is None else now
    if event.created_at > now:
        raise AuthError("authorization token is not valid yet")

    expiration = event.get_first_tag_value("expiration")
    try:
        expires_at = int(expiration) if expiration is not None else 0
    except ValueError as exc:
        raise AuthError("authorization token expiration is invalid") from exc

    if expires_at <= now:
        raise AuthError("authorization token has expired")

    verbs = {tag.key for tag in event.tags if tag.type == "t"}
    if action not in verbs:
        raise AuthError(f"authorization token does not allow {action}")

    server_tags = {tag.key.lower() for tag in event.tags if tag.type == "server"}
    if server_tags:
        if host is None or host.lower() not in server_tags:
            raise AuthError("authorization token is not valid for this server")

    if blob_hash is not None:
        hashes = {tag.key.lower() for tag in event.tags if tag.type == "x"}
        if blob_hash.lower() not in hashes:
            raise AuthError("authorization token is not scoped to this blob")

    return AuthResult(
        pubkey=event.pubkey,
        event=event,
        payload=None,
        scheme="blossom",
    )


async def authenticate_request(
    request,
    *,
    public_url: str,
    action: Optional[str] = None,
    blob_hash: Optional[str] = None,
    require: bool = True,
) -> Optional[AuthResult]:
    header = request.headers.get("Authorization")
    if not header:
        if require:
            raise AuthError("missing Authorization header")
        return None

    try:
        event = parse_authorization_header(header)
    except Nip98Error as exc:
        raise AuthError(exc.reason, exc.status) from exc

    if event.kind == EventKind.HttpAuth:
        try:
            auth = validate_nip98(
                event,
                url=public_url.rstrip("/") + str(request.rel_url),
                method=request.method,
            )
        except Nip98Error as exc:
            raise AuthError(exc.reason, exc.status) from exc

        return AuthResult(
            pubkey=auth.pubkey,
            event=auth.event,
            payload=auth.payload,
            scheme="nip98",
        )

    if event.kind == EventKind.BlossomAuth:
        if action is None:
            raise AuthError("authorization token requires an action")

        host = urlsplit(public_url).hostname
        return validate_blossom_token(
            event,
            action=action,
            host=host,
            blob_hash=blob_hash,
        )

    raise AuthError("unsupported authorization event kind")
