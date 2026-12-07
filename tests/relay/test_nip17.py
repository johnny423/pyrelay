import uuid

import attr
import pytest

from pyrelay.nostr.event import EventKind, NostrTag
from pyrelay.nostr.event_builder import EventBuilder
from pyrelay.nostr.filters import NostrFilter
from pyrelay.nostr.msgs import (
    NostrAuth,
    NostrAuthChallenge,
    NostrClosed,
    NostrCommandResults,
    NostrEOSE,
    NostrEventUpdate,
    NostrRequest,
)
from pyrelay.nostr.serialize import dumps, loads
from pyrelay.relay.bootstrap import get_uow_factory
from pyrelay.relay.client_session import BaseClientSession
from pyrelay.relay.dispatcher import RelayDispatcher
from pyrelay.relay.handlers.auth_handler import authenticate
from pyrelay.relay.handlers.send_event_handler import send_event
from pyrelay.relay.nip17 import can_access_event, requires_authentication
from pyrelay.relay.nip40 import expiration_timestamp, is_expired


class MockClientSession(BaseClientSession):
    def __init__(self) -> None:
        super().__init__()
        self.uid = uuid.uuid4()
        self.sent = []

    async def send(self, message) -> None:
        self.sent.append(message)


@pytest.fixture
def builder() -> EventBuilder:
    return EventBuilder.from_generated()


def make_auth_event(
    builder: EventBuilder,
    client: MockClientSession,
    challenge: str = None,
    created_at: int = None,
):
    return builder.create_event(
        "",
        kind=EventKind.Auth,
        tags=[
            NostrTag("relay", "wss://relay.example", []),
            NostrTag("challenge", challenge or client.challenge, []),
        ],
        created_at=created_at,
    )


def make_gift_wrap(
    builder: EventBuilder,
    recipient: str,
    kind: EventKind = EventKind.GiftWrap,
    created_at: int = None,
):
    return builder.create_event(
        "ciphertext",
        kind=kind,
        tags=[NostrTag("p", recipient, [])],
        created_at=created_at,
    )


def make_dispatcher() -> RelayDispatcher:
    return RelayDispatcher(get_uow_factory(in_memory=True))


def test_auth_challenge_roundtrip():
    message = loads(dumps(NostrAuthChallenge("challenge-1")))
    assert isinstance(message, NostrAuthChallenge)
    assert message.challenge == "challenge-1"


def test_auth_event_roundtrip(builder):
    client = MockClientSession()
    event = make_auth_event(builder, client)

    message = loads(dumps(NostrAuth(event)))

    assert isinstance(message, NostrAuth)
    assert message.event.id == event.id


@pytest.mark.asyncio
async def test_auth_success(builder):
    client = MockClientSession()
    event = make_auth_event(builder, client)

    await authenticate(client, NostrAuth(event))

    assert event.pubkey in client.authenticated_pubkeys
    assert client.sent[-1].serialize() == ["OK", event.id, True, ""]


@pytest.mark.asyncio
async def test_auth_wrong_challenge(builder):
    client = MockClientSession()
    event = make_auth_event(builder, client, challenge="wrong")

    await authenticate(client, NostrAuth(event))

    result = client.sent[-1]
    assert isinstance(result, NostrCommandResults)
    assert result.saved is False
    assert result.message.startswith("invalid:")
    assert not client.authenticated_pubkeys


@pytest.mark.asyncio
async def test_auth_wrong_kind(builder):
    client = MockClientSession()
    event = builder.create_event(
        "",
        kind=EventKind.TextNote,
        tags=[NostrTag("challenge", client.challenge, [])],
    )

    await authenticate(client, NostrAuth(event))

    assert client.sent[-1].saved is False
    assert not client.authenticated_pubkeys


@pytest.mark.asyncio
async def test_auth_stale_timestamp(builder):
    client = MockClientSession()
    event = make_auth_event(builder, client, created_at=1)

    await authenticate(client, NostrAuth(event))

    result = client.sent[-1]
    assert result.saved is False
    assert "created_at" in result.message


@pytest.mark.asyncio
async def test_auth_invalid_signature(builder):
    client = MockClientSession()
    event = make_auth_event(builder, client)

    await authenticate(client, NostrAuth(attr.evolve(event, sig="00" * 64)))

    result = client.sent[-1]
    assert result.saved is False
    assert "signature" in result.message
    assert not client.authenticated_pubkeys


def test_gift_wrap_access(builder):
    recipient = EventBuilder.from_generated().pub_key
    other = EventBuilder.from_generated().pub_key
    wrap = make_gift_wrap(builder, recipient)
    note = builder.create_event("public")

    assert not can_access_event(wrap, set())
    assert not can_access_event(wrap, {other})
    assert can_access_event(wrap, {recipient})
    assert can_access_event(note, set())


def test_requires_authentication():
    assert requires_authentication([NostrFilter(kinds=[EventKind.GiftWrap])])
    assert requires_authentication([NostrFilter(kinds=[1059, 21059])])
    assert not requires_authentication([NostrFilter(kinds=[1, 1059])])
    assert not requires_authentication([NostrFilter()])
    assert not requires_authentication([])


def test_expiration_timestamp(builder):
    event = builder.create_event("expiring", tags=[NostrTag("expiration", "1000", [])])

    assert expiration_timestamp(event) == 1000
    assert not is_expired(event, now=999)
    assert is_expired(event, now=1000)
    assert is_expired(event, now=1001)


def test_invalid_expiration_is_ignored(builder):
    event = builder.create_event(
        "expiring", tags=[NostrTag("expiration", "not-a-number", [])]
    )

    assert expiration_timestamp(event) is None
    assert not is_expired(event)


@pytest.mark.asyncio
async def test_expired_event_is_rejected(builder):
    uow = get_uow_factory(in_memory=True)()
    client = MockClientSession()
    event = builder.create_event("expired", tags=[NostrTag("expiration", "1", [])])

    await send_event(uow, client, event)

    result = client.sent[-1]
    assert isinstance(result, NostrCommandResults)
    assert result.saved is False
    assert "expired" in result.message

    async with uow:
        assert await uow.events.query() == []


@pytest.mark.asyncio
async def test_ephemeral_gift_wrap_is_not_stored(builder):
    dispatcher = make_dispatcher()
    subscriber = MockClientSession()
    await dispatcher.handle(subscriber, NostrRequest("live", [NostrFilter()]))
    assert isinstance(subscriber.sent[-1], NostrEOSE)

    event = builder.create_event("live", kind=EventKind.Ephemeral_20001)
    await dispatcher.handle(MockClientSession(), event)

    assert isinstance(subscriber.sent[-1], NostrEventUpdate)
    async with dispatcher.uow_factory() as uow:
        assert await uow.events.query() == []


@pytest.mark.asyncio
async def test_gift_wrap_only_subscription_requires_auth(builder):
    dispatcher = make_dispatcher()
    recipient = EventBuilder.from_generated().pub_key
    await dispatcher.handle(MockClientSession(), make_gift_wrap(builder, recipient))

    client = MockClientSession()
    request = NostrRequest("dm", [NostrFilter(kinds=[EventKind.GiftWrap])])
    await dispatcher.handle(client, request)

    assert len(client.sent) == 1
    closed = client.sent[0]
    assert isinstance(closed, NostrClosed)
    assert closed.message.startswith("auth-required:")


@pytest.mark.asyncio
async def test_recipient_receives_stored_gift_wrap(builder):
    dispatcher = make_dispatcher()
    recipient = EventBuilder.from_generated().pub_key
    wrap = make_gift_wrap(builder, recipient)
    await dispatcher.handle(MockClientSession(), wrap)

    client = MockClientSession()
    client.authenticated_pubkeys.add(recipient)
    request = NostrRequest("dm", [NostrFilter(kinds=[EventKind.GiftWrap])])
    await dispatcher.handle(client, request)

    assert isinstance(client.sent[0], NostrEventUpdate)
    assert client.sent[0].event.id == wrap.id
    assert isinstance(client.sent[1], NostrEOSE)


@pytest.mark.asyncio
async def test_non_recipient_does_not_receive_gift_wrap(builder):
    dispatcher = make_dispatcher()
    recipient = EventBuilder.from_generated().pub_key
    other = EventBuilder.from_generated().pub_key
    await dispatcher.handle(MockClientSession(), make_gift_wrap(builder, recipient))

    client = MockClientSession()
    client.authenticated_pubkeys.add(other)
    await dispatcher.handle(client, NostrRequest("all", [NostrFilter()]))

    assert [type(message) for message in client.sent] == [NostrEOSE]


@pytest.mark.asyncio
async def test_live_gift_wrap_is_only_broadcast_to_recipient(builder):
    dispatcher = make_dispatcher()
    recipient = EventBuilder.from_generated().pub_key
    other = EventBuilder.from_generated().pub_key

    recipient_client = MockClientSession()
    recipient_client.authenticated_pubkeys.add(recipient)
    await dispatcher.handle(
        recipient_client, NostrRequest("recipient", [NostrFilter()])
    )

    other_client = MockClientSession()
    other_client.authenticated_pubkeys.add(other)
    await dispatcher.handle(other_client, NostrRequest("other", [NostrFilter()]))

    wrap = make_gift_wrap(builder, recipient)
    await dispatcher.handle(MockClientSession(), wrap)

    assert isinstance(recipient_client.sent[-1], NostrEventUpdate)
    assert recipient_client.sent[-1].event.id == wrap.id
    assert isinstance(other_client.sent[-1], NostrEOSE)


@pytest.mark.asyncio
async def test_deletion_requires_author(builder):
    dispatcher = make_dispatcher()
    author = EventBuilder.from_generated()
    note = author.create_event("delete me")
    await dispatcher.handle(MockClientSession(), note)

    attacker = EventBuilder.from_generated()
    attacker_delete = attacker.create_event(
        "", kind=EventKind.EventDeletion, tags=[NostrTag("e", note.id, [])]
    )
    await dispatcher.handle(MockClientSession(), attacker_delete)

    async with dispatcher.uow_factory() as uow:
        assert await uow.events.query(NostrFilter(ids=[note.id])) != []

    author_delete = author.create_event(
        "", kind=EventKind.EventDeletion, tags=[NostrTag("e", note.id, [])]
    )
    await dispatcher.handle(MockClientSession(), author_delete)

    async with dispatcher.uow_factory() as uow:
        assert await uow.events.query(NostrFilter(ids=[note.id])) == []


@pytest.mark.asyncio
async def test_gift_wrap_recipient_can_delete_it(builder):
    dispatcher = make_dispatcher()
    recipient = EventBuilder.from_generated()
    wrap = make_gift_wrap(builder, recipient.pub_key)
    await dispatcher.handle(MockClientSession(), wrap)

    delete = recipient.create_event(
        "", kind=EventKind.EventDeletion, tags=[NostrTag("e", wrap.id, [])]
    )
    await dispatcher.handle(MockClientSession(), delete)

    async with dispatcher.uow_factory() as uow:
        assert await uow.events.query(NostrFilter(ids=[wrap.id])) == []
