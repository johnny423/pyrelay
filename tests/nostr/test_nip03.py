import time

import pytest

from pyrelay.nostr.event import EventKind, NostrTag
from pyrelay.nostr.event_builder import EventBuilder
from pyrelay.nostr.filters import NostrFilter
from pyrelay.relay.bootstrap import get_uow_factory
from pyrelay.relay.client_session import BaseClientSession
from pyrelay.relay.handlers.send_event_handler import send_event


class MockClientSession(BaseClientSession):
    def __init__(self) -> None:
        super().__init__()
        self.sent = []

    async def send(self, message) -> None:
        self.sent.append(message)


async def publish(uow, event):
    client = MockClientSession()
    await send_event(uow, client, event)
    return client.sent[-1]


def test_kind_1040_is_opentimestamps_attestation():
    assert EventKind.OpenTimestampsAttestation == 1040
    assert int(EventKind.OpenTimestampsAttestation) == 1040


def test_kind_1040_is_not_ephemeral():
    from pyrelay.nostr.event import is_ephemeral

    assert not is_ephemeral(EventKind.OpenTimestampsAttestation)


def test_kind_1040_is_not_replaceable():
    from pyrelay.nostr.event import is_replaceable

    assert not is_replaceable(EventKind.OpenTimestampsAttestation)


def test_kind_1040_is_not_addressable():
    from pyrelay.nostr.event import is_addressable

    assert not is_addressable(EventKind.OpenTimestampsAttestation)


def test_create_opentimestamps_attestation_event():
    builder = EventBuilder.from_generated()
    target_event_id = "a" * 64

    event = builder.create_event(
        content="base64-encoded-ots-proof-data",
        kind=EventKind.OpenTimestampsAttestation,
        tags=[
            NostrTag("e", target_event_id, []),
            NostrTag("k", "1", []),
        ],
        created_at=int(time.time()),
    )

    assert event.kind == EventKind.OpenTimestampsAttestation
    assert event.verify()
    assert event.e_tags == {target_event_id}


@pytest.mark.asyncio
async def test_opentimestamps_attestation_can_be_stored():
    uow = get_uow_factory(in_memory=True)()
    builder = EventBuilder.from_generated()

    event = builder.create_event(
        content="base64-encoded-ots-proof-data",
        kind=EventKind.OpenTimestampsAttestation,
        tags=[
            NostrTag("e", "b" * 64, []),
            NostrTag("k", "1", []),
        ],
        created_at=int(time.time()),
    )

    result = await publish(uow, event)
    assert result.saved is True

    async with uow:
        events = await uow.events.query(
            NostrFilter(kinds=[EventKind.OpenTimestampsAttestation])
        )

    assert len(events) == 1
    assert events[0].id == event.id
