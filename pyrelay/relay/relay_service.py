import logging
from abc import ABC, abstractmethod
from collections import UserDict
from typing import Collection

import attr

from pyrelay.nostr.event import EventId, NostrEvent
from pyrelay.nostr.filters import NostrFilter, apply_many
from pyrelay.nostr.msgs import NostrEventUpdate, NostrRequest
from pyrelay.relay.client_session import ClientSession
from pyrelay.relay.nip17 import can_access_event, is_gift_wrap
from pyrelay.relay.nip40 import is_expired
from pyrelay.relay.nip_config import nips_config

logging.basicConfig(format="%(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger("RELAY")


class EventsRepository(ABC):
    @abstractmethod
    async def add(self, event: NostrEvent) -> None:
        """
        Saves new event
        """

    @abstractmethod
    async def query(self, *filters: NostrFilter) -> Collection[NostrEvent]:
        """
        Fetch stored events that match one of the filters
        """

    async def delete(self, event_ids: Collection[EventId]) -> None:
        """
        Mark event ids as deleted
        """

    async def erase(self, event_ids: Collection[EventId]) -> None:
        """
        Permanently remove event ids. Repositories that only soft-delete should
        override this method.
        """
        await self.delete(event_ids)

    async def erase_all_from(self, pubkey: str) -> None:
        """
        NIP-62: permanently erase every event authored by pubkey plus the gift
        wraps addressed to it.
        """
        events = await self.query()
        event_ids = [
            event.id
            for event in events
            if event.pubkey == pubkey
            or (is_gift_wrap(event) and pubkey in event.p_tags)
        ]
        await self.erase(event_ids)

    async def mark_vanished(self, pubkey: str) -> None:
        """
        Remember that a pubkey requested to vanish.
        """

    async def is_vanished(self, pubkey: str) -> bool:
        return False

    async def has_vanished(self, pubkeys: Collection[str]) -> bool:
        return False


@attr.s(auto_attribs=True)
class Subscription:
    """
    Single client register for updates
    """

    request: NostrRequest
    client_session: ClientSession

    async def update(self, event: NostrEvent) -> None:
        if nips_config.nip_40 and is_expired(event):
            return

        if (
            nips_config.nip_17
            and nips_config.nip_42
            and not can_access_event(event, self.client_session.authenticated_pubkeys)
        ):
            return

        if apply_many(event, *self.request.filters):
            update = NostrEventUpdate(
                subscription_id=self.request.subscription_id, event=event
            )
            await self.client_session.send(update)


class Subscriptions(UserDict[str, Subscription]):
    def subscribe(self, request: NostrRequest, client: ClientSession) -> None:
        self[request.subscription_id] = Subscription(request, client)
        client.on_close = lambda: self.pop(request.subscription_id, None)

    def unsubscribe(self, subscription_id: str) -> None:
        try:
            del self[subscription_id]
        except KeyError:
            logger.warning(
                "Trying to unsubscribe id=%s but it doesn't exists", subscription_id
            )

    async def broadcast(self, event: NostrEvent) -> None:
        for subscription in self.values():
            await subscription.update(event)
