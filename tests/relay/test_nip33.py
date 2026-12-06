import uuid

import pytest

from pyrelay.nostr.event import EventKind, NostrTag
from pyrelay.nostr.event_builder import EventBuilder
from pyrelay.nostr.filters import NostrFilter
from pyrelay.nostr.msgs import NostrCommandResults
from pyrelay.relay.bootstrap import get_uow_factory
from pyrelay.relay.client_session import BaseClientSession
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


def make_addressable(builder, d_value, content="content", created_at=None):
    return builder.create_event(
        content,
        kind=EventKind(30023),
        tags=[NostrTag("d", d_value, [])],
        created_at=created_at,
    )


@pytest.mark.asyncio
async def test_replaceable_kind_keeps_latest():
    uow = get_uow_factory(in_memory=True)()
    builder = EventBuilder.from_generated()

    old = builder.create_event("old", kind=EventKind.Metadata, created_at=100)
    new = builder.create_event("new", kind=EventKind.Metadata, created_at=200)

    assert (await publish(uow, old)).saved is True
    assert (await publish(uow, new)).saved is True

    async with uow:
        events = await uow.events.query(NostrFilter(kinds=[EventKind.Metadata]))

    assert [event.id for event in events] == [new.id]


@pytest.mark.asyncio
async def test_older_replaceable_event_is_rejected():
    uow = get_uow_factory(in_memory=True)()
    builder = EventBuilder.from_generated()

    new = builder.create_event("new", kind=EventKind.Metadata, created_at=200)
    old = builder.create_event("old", kind=EventKind.Metadata, created_at=100)

    assert (await publish(uow, new)).saved is True
    result = await publish(uow, old)

    assert result.saved is False
    assert "superseded" in result.message

    async with uow:
        events = await uow.events.query(NostrFilter(kinds=[EventKind.Metadata]))

    assert [event.id for event in events] == [new.id]


@pytest.mark.asyncio
async def test_replaceable_tie_keeps_lowest_id():
    uow = get_uow_factory(in_memory=True)()
    builder = EventBuilder.from_generated()

    first = builder.create_event("a", kind=EventKind.Metadata, created_at=100)
    second = builder.create_event("b", kind=EventKind.Metadata, created_at=100)
    lowest, highest = sorted([first, second], key=lambda event: event.id)

    assert (await publish(uow, highest)).saved is True
    assert (await publish(uow, lowest)).saved is True
    result = await publish(uow, highest)

    assert result.saved is False
    assert "superseded" in result.message

    async with uow:
        events = await uow.events.query(NostrFilter(kinds=[EventKind.Metadata]))

    assert [event.id for event in events] == [lowest.id]


@pytest.mark.asyncio
async def test_addressable_event_keeps_latest_per_d_tag():
    uow = get_uow_factory(in_memory=True)()
    builder = EventBuilder.from_generated()

    old = make_addressable(builder, "article", "old", created_at=100)
    new = make_addressable(builder, "article", "new", created_at=200)
    other = make_addressable(builder, "other", "other", created_at=150)

    assert (await publish(uow, old)).saved is True
    assert (await publish(uow, new)).saved is True
    assert (await publish(uow, other)).saved is True

    async with uow:
        events = await uow.events.query(NostrFilter(kinds=[EventKind(30023)]))

    by_content = {event.content: event for event in events}
    assert set(by_content) == {"new", "other"}


@pytest.mark.asyncio
async def test_addressable_without_d_tag_uses_empty_value():
    uow = get_uow_factory(in_memory=True)()
    builder = EventBuilder.from_generated()

    old = builder.create_event("old", kind=EventKind(30023), created_at=100)
    new = builder.create_event("new", kind=EventKind(30023), created_at=200)

    assert (await publish(uow, old)).saved is True
    assert (await publish(uow, new)).saved is True

    async with uow:
        events = await uow.events.query(NostrFilter(kinds=[EventKind(30023)]))

    assert [event.id for event in events] == [new.id]


@pytest.mark.asyncio
async def test_duplicate_event_is_idempotent():
    uow = get_uow_factory(in_memory=True)()
    builder = EventBuilder.from_generated()
    event = builder.create_event("same", kind=EventKind.Metadata, created_at=100)

    assert (await publish(uow, event)).saved is True
    assert (await publish(uow, event)).saved is True

    async with uow:
        events = await uow.events.query(NostrFilter(kinds=[EventKind.Metadata]))

    assert [stored.id for stored in events] == [event.id]


@pytest.mark.asyncio
async def test_deletion_by_a_tag():
    uow = get_uow_factory(in_memory=True)()
    author = EventBuilder.from_generated()

    article = make_addressable(author, "article", "article", created_at=100)
    other = make_addressable(author, "other", "other", created_at=100)
    deletion = author.create_event(
        "",
        kind=EventKind.EventDeletion,
        tags=[
            NostrTag(
                "a",
                f"30023:{author.pub_key}:article",
                [],
            )
        ],
        created_at=150,
    )

    assert (await publish(uow, article)).saved is True
    assert (await publish(uow, other)).saved is True
    assert (await publish(uow, deletion)).saved is True

    async with uow:
        events = await uow.events.query(NostrFilter(kinds=[EventKind(30023)]))

    assert [event.id for event in events] == [other.id]


@pytest.mark.asyncio
async def test_deletion_by_a_tag_ignores_regular_kinds():
    uow = get_uow_factory(in_memory=True)()
    author = EventBuilder.from_generated()

    note = author.create_event("note", created_at=100)
    deletion = author.create_event(
        "",
        kind=EventKind.EventDeletion,
        tags=[NostrTag("a", f"1:{author.pub_key}:", [])],
        created_at=150,
    )

    assert (await publish(uow, note)).saved is True
    assert (await publish(uow, deletion)).saved is True

    async with uow:
        events = await uow.events.query(NostrFilter(ids=[note.id]))

    assert [event.id for event in events] == [note.id]


@pytest.mark.asyncio
async def test_deletion_by_a_tag_requires_author():
    uow = get_uow_factory(in_memory=True)()
    author = EventBuilder.from_generated()
    attacker = EventBuilder.from_generated()

    article = make_addressable(author, "article", "article", created_at=100)
    deletion = attacker.create_event(
        "",
        kind=EventKind.EventDeletion,
        tags=[NostrTag("a", f"30023:{author.pub_key}:article", [])],
        created_at=150,
    )

    assert (await publish(uow, article)).saved is True
    assert (await publish(uow, deletion)).saved is True

    async with uow:
        events = await uow.events.query(NostrFilter(ids=[article.id]))

    assert [event.id for event in events] == [article.id]
