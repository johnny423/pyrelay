from time import time
from typing import Optional

from pyrelay.nostr.event import NostrEvent


def expiration_timestamp(event: NostrEvent) -> Optional[int]:
    """
    NIP-40: returns the earliest valid "expiration" tag value, if any.
    """
    timestamps: list[int] = []
    for value in event.get_tags_keys("expiration"):
        try:
            timestamps.append(int(value))
        except (TypeError, ValueError):
            continue

    return min(timestamps) if timestamps else None


def is_expired(event: NostrEvent, now: Optional[int] = None) -> bool:
    timestamp = expiration_timestamp(event)
    if timestamp is None:
        return False

    return timestamp <= int(time() if now is None else now)
