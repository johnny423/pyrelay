from typing import Optional

from pyrelay.nostr.event import (
    EventKind,
    NostrEvent,
    is_addressable,
    is_ephemeral,
    is_replaceable,
)
from pyrelay.nostr.filters import NostrFilter
from pyrelay.nostr.msgs import NostrCommandResults
from pyrelay.relay.client_session import ClientSession
from pyrelay.relay.nip17 import is_gift_wrap
from pyrelay.relay.nip40 import is_expired
from pyrelay.relay.nip_config import nips_config
from pyrelay.relay.relay_service import EventsRepository
from pyrelay.relay.replaceable import DUPLICATE, handle_replaceable
from pyrelay.relay.unit_of_work import UnitOfWork
from pyrelay.relay.vanish import handle_vanish


async def send_event(uow: UnitOfWork, client: ClientSession, event: NostrEvent) -> None:
    """
    NIP-01
    NIP-09 event deletion todo: test + support reference events
    NIP-20 command results
    """
    async with uow:
        msg = await _save_event(uow.events, event)

        if nips_config.nip_20:
            await client.send(msg)

        if msg.saved:
            await uow.subscriptions.broadcast(event)


async def _save_event(repo: EventsRepository, event: NostrEvent) -> NostrCommandResults:
    if not event.verify():
        return NostrCommandResults(
            event_id=event.id, saved=False, message="invalid: signature is wrong"
        )

    if nips_config.nip_40 and is_expired(event):
        return NostrCommandResults(
            event_id=event.id, saved=False, message="invalid: event is expired"
        )

    if event.kind in (
        EventKind.Auth,
        EventKind.BlossomAuth,
        EventKind.HttpAuth,
    ):
        # NIP-42, BUD-11 and NIP-98 authorization events are ephemeral and must
        # never be stored nor broadcast by the relay.
        return NostrCommandResults(
            event_id=event.id,
            saved=False,
            message="invalid: authentication events cannot be published",
        )

    if nips_config.nip_62 and event.kind == EventKind.VanishRequest:
        error = await handle_vanish(repo, event)
        if error:
            return NostrCommandResults(
                event_id=event.id, saved=False, message=f"invalid: {error}"
            )
    elif nips_config.nip_62:
        pubkeys = {event.pubkey}
        if is_gift_wrap(event):
            pubkeys |= event.p_tags
        if await repo.has_vanished(pubkeys):
            return NostrCommandResults(
                event_id=event.id,
                saved=False,
                message="blocked: pubkey has requested to vanish",
            )

    if nips_config.nip_9 and event.kind == EventKind.EventDeletion:  # type: ignore
        await _handle_delete_event(repo, event)

    if is_ephemeral(event.kind):  # type: ignore
        # NIP-01: ephemeral events are broadcast but not stored.
        return NostrCommandResults(event_id=event.id, saved=True)

    if nips_config.nip_33:
        result = await handle_replaceable(repo, event)
        if result == DUPLICATE:
            return NostrCommandResults(event_id=event.id, saved=True)
        if result:
            return NostrCommandResults(
                event_id=event.id, saved=False, message=f"invalid: {result}"
            )

    try:
        # todo: add duplicate validation
        await repo.add(event)
    except Exception:
        return NostrCommandResults(
            event_id=event.id, saved=False, message="error: failed to add event"
        )
    else:
        return NostrCommandResults(event_id=event.id, saved=True)


def _parse_address(value: str) -> Optional[tuple[EventKind, str, str]]:
    parts = value.split(":", 2)
    if len(parts) != 3:
        return None

    try:
        kind = EventKind(int(parts[0]))
    except ValueError:
        return None

    return kind, parts[1], parts[2]


async def _handle_delete_event(repo: EventsRepository, event: NostrEvent):
    """
    NIP-09: only the author may delete their own events. NIP-59 additionally
    allows a gift wrap recipient to delete the wrap.
    """
    to_delete: set[str] = set()

    event_ids = event.e_tags
    if event_ids:
        targets = await repo.query(NostrFilter(ids=list(event_ids)))
        for target in targets:
            if target.kind == EventKind.EventDeletion:
                continue

            if target.pubkey == event.pubkey:
                to_delete.add(target.id)
            elif is_gift_wrap(target) and event.pubkey in target.p_tags:
                to_delete.add(target.id)

    for address in event.get_tags_keys("a"):
        parsed = _parse_address(address)
        if parsed is None:
            continue

        kind, author, d_value = parsed
        if author != event.pubkey:
            continue
        if not (is_replaceable(kind) or is_addressable(kind)):
            continue

        targets = await repo.query(NostrFilter(kinds=[kind], authors=[author]))
        for target in targets:
            if target.kind == EventKind.EventDeletion:
                continue
            if target.created_at > event.created_at:
                continue
            if is_addressable(kind):
                if (target.get_first_tag_value("d") or "") != d_value:
                    continue

            to_delete.add(target.id)

    if to_delete:
        await repo.delete(list(to_delete))
