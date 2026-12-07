from typing import Optional

from pyrelay.nostr.event import NostrEvent
from pyrelay.relay.config import settings
from pyrelay.relay.relay_service import EventsRepository


def _normalize_url(url: str) -> str:
    return url.rstrip("/")


def matches_this_relay(event: NostrEvent) -> bool:
    relay_tags = event.get_tags_keys("relay")
    if not relay_tags:
        return False

    if "ALL_RELAYS" in relay_tags:
        return True

    # Without a configured public URL the relay cannot compare itself against
    # the tag, so it accepts any targeted request.
    if settings.RELAY_URL is None:
        return True

    expected = _normalize_url(settings.RELAY_URL)
    return expected in {_normalize_url(url) for url in relay_tags}


async def handle_vanish(repo: EventsRepository, event: NostrEvent) -> Optional[str]:
    """
    NIP-62: erase every event from the author and remember the pubkey so old
    events cannot be re-broadcasted.
    """
    if not event.get_tags_keys("relay"):
        return "missing relay tag"

    if not matches_this_relay(event):
        return "relay tag does not match this relay"

    await repo.erase_all_from(event.pubkey)
    await repo.mark_vanished(event.pubkey)
    return None
