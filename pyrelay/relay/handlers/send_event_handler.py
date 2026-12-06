from pyrelay.nostr.event import EventKind, NostrEvent, is_ephemeral
from pyrelay.nostr.filters import NostrFilter
from pyrelay.nostr.msgs import NostrCommandResults
from pyrelay.relay.client_session import ClientSession
from pyrelay.relay.nip17 import is_gift_wrap
from pyrelay.relay.nip40 import is_expired
from pyrelay.relay.nip_config import nips_config
from pyrelay.relay.relay_service import EventsRepository
from pyrelay.relay.unit_of_work import UnitOfWork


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

    if event.kind == EventKind.Auth:
        # NIP-42: authentication events are ephemeral and must never be stored
        # nor broadcast.
        return NostrCommandResults(
            event_id=event.id,
            saved=False,
            message="invalid: authentication events cannot be published",
        )

    if nips_config.nip_9 and event.kind == EventKind.EventDeletion:  # type: ignore
        await _handle_delete_event(repo, event)

    if is_ephemeral(event.kind):  # type: ignore
        # NIP-01: ephemeral events are broadcast but not stored.
        return NostrCommandResults(event_id=event.id, saved=True)

    try:
        # todo: add duplicate validation
        await repo.add(event)
    except Exception:
        return NostrCommandResults(
            event_id=event.id, saved=False, message="error: failed to add event"
        )
    else:
        return NostrCommandResults(event_id=event.id, saved=True)


async def _handle_delete_event(repo: EventsRepository, event: NostrEvent):
    """
    NIP-09: only the author may delete their own events. NIP-59 additionally
    allows a gift wrap recipient to delete the wrap.
    """
    event_ids = event.e_tags
    if not event_ids:
        return

    targets = await repo.query(NostrFilter(ids=list(event_ids)))
    to_delete = []
    for target in targets:
        if target.kind == EventKind.EventDeletion:
            continue

        if target.pubkey == event.pubkey:
            to_delete.append(target.id)
        elif is_gift_wrap(target) and event.pubkey in target.p_tags:
            to_delete.append(target.id)

    if to_delete:
        await repo.delete(to_delete)
