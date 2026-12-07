from typing import Optional

from pyrelay.nostr.event import NostrEvent, is_addressable, is_replaceable
from pyrelay.nostr.filters import NostrFilter
from pyrelay.relay.relay_service import EventsRepository

DUPLICATE = "duplicate"


def _is_newer(new_event: NostrEvent, old_event: NostrEvent) -> bool:
    if new_event.created_at != old_event.created_at:
        return new_event.created_at > old_event.created_at

    # NIP-01: in case of a timestamp tie, keep the lowest id.
    return new_event.id < old_event.id


async def handle_replaceable(
    repo: EventsRepository, event: NostrEvent
) -> Optional[str]:
    """
    NIP-01/NIP-33: keep only the latest replaceable or addressable event.

    Returns None when the event should be stored, DUPLICATE when it is already
    stored, or an error message when it was superseded by a newer version.
    """
    if not (is_replaceable(event.kind) or is_addressable(event.kind)):
        return None

    existing = await repo.query(NostrFilter(kinds=[event.kind], authors=[event.pubkey]))

    if is_addressable(event.kind):
        d_value = event.get_first_tag_value("d") or ""
        existing = [
            old_event
            for old_event in existing
            if (old_event.get_first_tag_value("d") or "") == d_value
        ]

    delete_ids = []
    duplicate = False
    superseded = False

    for old_event in existing:
        if old_event.id == event.id:
            duplicate = True
        elif _is_newer(event, old_event):
            delete_ids.append(old_event.id)
        else:
            superseded = True

    if superseded:
        return "superseded by a newer event"

    if delete_ids:
        await repo.delete(delete_ids)

    if duplicate:
        return DUPLICATE

    return None
