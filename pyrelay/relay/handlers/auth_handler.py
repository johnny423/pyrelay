import logging
from time import time
from typing import Optional

from pyrelay.nostr.event import EventKind
from pyrelay.nostr.msgs import NostrAuth, NostrCommandResults
from pyrelay.relay.client_session import ClientSession
from pyrelay.relay.config import settings
from pyrelay.relay.nip_config import nips_config

logger = logging.getLogger(__name__)

AUTH_MAX_AGE_SECONDS = 600


def _normalize_url(url: str) -> str:
    return url.rstrip("/")


def _validate(client: ClientSession, auth: NostrAuth) -> Optional[str]:
    event = auth.event

    if not nips_config.nip_42:
        return "authentication is disabled"

    if event.kind != EventKind.Auth:
        return "wrong kind"

    try:
        if not event.verify():
            return "signature is wrong"
    except Exception:
        return "signature is wrong"

    if client.challenge not in event.get_tags_keys("challenge"):
        return "challenge mismatch"

    relay_tags = event.get_tags_keys("relay")
    if not relay_tags:
        return "missing relay tag"

    if settings.RELAY_URL:
        expected = _normalize_url(settings.RELAY_URL)
        if expected not in {_normalize_url(url) for url in relay_tags}:
            return "relay mismatch"

    if abs(int(time()) - event.created_at) > AUTH_MAX_AGE_SECONDS:
        return "created_at is too old"

    return None


async def authenticate(client: ClientSession, auth: NostrAuth) -> None:
    """
    NIP-42: verify the signed authentication event and remember its pubkey for
    the duration of the connection.
    """
    event = auth.event
    error = _validate(client, auth)

    if error:
        logger.info("AUTH failed conn_uid=%s reason=%s", client.uid, error)
        await client.send(
            NostrCommandResults(
                event_id=event.id, saved=False, message=f"invalid: {error}"
            )
        )
        return

    client.authenticated_pubkeys.add(event.pubkey)
    logger.info("AUTH ok conn_uid=%s pubkey=%s", client.uid, event.pubkey)
    await client.send(NostrCommandResults(event_id=event.id, saved=True))
