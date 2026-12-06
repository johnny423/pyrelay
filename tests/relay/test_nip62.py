import uuid

import pytest

from pyrelay.nostr.event import EventKind, NostrTag
from pyrelay.nostr.event_builder import EventBuilder
from pyrelay.nostr.filters import NostrFilter
from pyrelay.nostr.msgs import NostrCommandResults
from pyrelay.relay.bootstrap import get_uow_factory
from pyrelay.relay.client_session import BaseClientSession
from pyrelay.relay.config import settings
from pyrelay.relay.handlers.send_event_handler import send_event


class MockClientSession(BaseClientSession):
    def __init__(self) -> None:
        super().__init__()
        self.uid = uuid.uuid4()
        self.sent = []

    async def send(self, message) -> None:
        self.sent.append(message)


async def publish(uow, event) -> NostrCommandResults:
    client = MockClientSession()
    await send_event(uow, client, event)
    return client.sent[-1]


def make_vanish(builder, relay="ALL_RELAYS", created_at=None):
    return builder.create_event(
        "vanish",
        kind=EventKind.VanishRequest,
        tags=[NostrTag("relay", relay, [])],
        created_at=created_at,
    )


def make_gift_wrap(builder, recipient):
    return builder.create_event(
        "ciphertext", kind=EventKind.GiftWrap, tags=[NostrTag("p", recipient, [])]
    )


@pytest.mark.asyncio
async def test_vanish_erases_author_events_and_addressed_gift_wraps():
    uow = get_uow_factory(in_memory=True)()
    author = EventBuilder.from_generated()
    other = EventBuilder.from_generated()
    sender = EventBuilder.from_generated()

    note = author.create_event("note")
    other_note = other.create_event("other")
    wrap = make_gift_wrap(sender, author.pub_key)
    vanish = make_vanish(author)

    for event in (note, other_note, wrap):
        assert (await publish(uow, event)).saved is True

    result = await publish(uow, vanish)

    assert result.saved is True

    async with uow:
        assert await uow.events.query(NostrFilter(ids=[note.id])) == []
        assert await uow.events.query(NostrFilter(ids=[wrap.id])) == []
        assert await uow.events.query(NostrFilter(ids=[other_note.id])) != []
        assert await uow.events.query(NostrFilter(ids=[vanish.id])) != []


@pytest.mark.asyncio
async def test_vanished_pubkey_cannot_publish_again():
    uow = get_uow_factory(in_memory=True)()
    author = EventBuilder.from_generated()
    sender = EventBuilder.from_generated()

    assert (await publish(uow, make_vanish(author))).saved is True

    note = author.create_event("again")
    result = await publish(uow, note)

    assert result.saved is False
    assert "vanish" in result.message

    wrap = make_gift_wrap(sender, author.pub_key)
    result = await publish(uow, wrap)

    assert result.saved is False
    assert "vanish" in result.message

    async with uow:
        assert await uow.events.query(NostrFilter(ids=[note.id])) == []
        assert await uow.events.query(NostrFilter(ids=[wrap.id])) == []


@pytest.mark.asyncio
async def test_vanish_requires_relay_tag():
    uow = get_uow_factory(in_memory=True)()
    author = EventBuilder.from_generated()
    vanish = author.create_event("", kind=EventKind.VanishRequest)

    result = await publish(uow, vanish)

    assert result.saved is False
    assert "relay tag" in result.message


@pytest.mark.asyncio
async def test_vanish_rejects_unrelated_relay(monkeypatch):
    monkeypatch.setattr(settings, "RELAY_URL", "wss://relay.example")
    uow = get_uow_factory(in_memory=True)()
    author = EventBuilder.from_generated()

    note = author.create_event("keep me")
    assert (await publish(uow, note)).saved is True

    vanish = make_vanish(author, relay="wss://other.example")
    result = await publish(uow, vanish)

    assert result.saved is False
    assert "does not match" in result.message

    async with uow:
        assert await uow.events.query(NostrFilter(ids=[note.id])) != []


@pytest.mark.asyncio
async def test_all_relays_vanish_wins_over_relay_url(monkeypatch):
    monkeypatch.setattr(settings, "RELAY_URL", "wss://relay.example")
    uow = get_uow_factory(in_memory=True)()
    author = EventBuilder.from_generated()

    note = author.create_event("erase me")
    assert (await publish(uow, note)).saved is True

    result = await publish(uow, make_vanish(author, relay="ALL_RELAYS"))

    assert result.saved is True

    async with uow:
        assert await uow.events.query(NostrFilter(ids=[note.id])) == []
