from typing import Collection

from pyrelay.nostr.event import NostrEvent
from pyrelay.nostr.filters import NostrFilter

# NIP-59 gift wraps. kind 21059 is the ephemeral variant.
GIFT_WRAP_KINDS = {1059, 21059}


def is_gift_wrap(event: NostrEvent) -> bool:
    return int(event.kind) in GIFT_WRAP_KINDS


def can_access_event(event: NostrEvent, authenticated_pubkeys: Collection[str]) -> bool:
    """
    NIP-59: relays SHOULD only serve gift wraps to the recipient marked in the
    "p" tag. Regular events remain public.
    """
    if not is_gift_wrap(event):
        return True

    return bool(set(authenticated_pubkeys) & event.p_tags)


def _is_gift_wrap_only(filt: NostrFilter) -> bool:
    return bool(filt.kinds) and all(int(kind) in GIFT_WRAP_KINDS for kind in filt.kinds)


def requires_authentication(filters: Collection[NostrFilter]) -> bool:
    """
    True when every requested filter is exclusively about gift wraps. Such a
    subscription cannot be served at all without NIP-42 AUTH.
    """
    return bool(filters) and all(_is_gift_wrap_only(filt) for filt in filters)
