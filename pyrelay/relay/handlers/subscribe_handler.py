from typing import Collection

from pyrelay.nostr.event import NostrEvent
from pyrelay.nostr.msgs import NostrClosed, NostrEOSE, NostrEventUpdate, NostrRequest
from pyrelay.relay.client_session import ClientSession
from pyrelay.relay.nip17 import can_access_event, requires_authentication
from pyrelay.relay.nip40 import is_expired
from pyrelay.relay.nip_config import nips_config
from pyrelay.relay.unit_of_work import UnitOfWork


async def subscribe(
    uow: UnitOfWork, client: ClientSession, request: NostrRequest
) -> None:
    if (
        nips_config.nip_17
        and nips_config.nip_42
        and not client.authenticated_pubkeys
        and requires_authentication(request.filters)
    ):
        await client.send(
            NostrClosed(
                request.subscription_id,
                "auth-required: authentication is required to read gift wraps",
            )
        )
        return

    async with uow:
        events = await uow.events.query(*request.filters)
        events = [
            event
            for event in events
            if not (nips_config.nip_40 and is_expired(event))
            and _can_read(event, client)
        ]
        await _send_stored_events(client, request.subscription_id, events)

        uow.subscriptions.subscribe(request, client)


def _can_read(event: NostrEvent, client: ClientSession) -> bool:
    if not (nips_config.nip_17 and nips_config.nip_42):
        return True

    return can_access_event(event, client.authenticated_pubkeys)


async def _send_stored_events(
    client: ClientSession,
    subscription_id: str,
    events: Collection[NostrEvent],
) -> None:
    for event in events:
        event_update = NostrEventUpdate(subscription_id=subscription_id, event=event)
        await client.send(event_update)

    if nips_config.nip_15:
        endmsg = NostrEOSE(subscription_id)
        await client.send(endmsg)
