import uuid

import pytest
from sqlalchemy.orm import clear_mappers

from pyrelay.nostr.event import EventKind, NostrTag
from pyrelay.nostr.event_builder import EventBuilder
from pyrelay.nostr.filters import NostrFilter
from pyrelay.relay.bootstrap import set_up_session_maker
from pyrelay.relay.client_session import BaseClientSession
from pyrelay.relay.handlers.send_event_handler import send_event
from pyrelay.relay.relay_service import Subscriptions
from pyrelay.relay.unit_of_work import SqlAlchemyUOW


class MockClientSession(BaseClientSession):
    def __init__(self) -> None:
        super().__init__()
        self.uid = uuid.uuid4()
        self.sent = []

    async def send(self, message) -> None:
        self.sent.append(message)


@pytest.fixture
def session_maker(tmp_path):
    clear_mappers()
    path = tmp_path / "test.db"
    yield set_up_session_maker(f"sqlite:///{path}", f"sqlite+aiosqlite:///{path}")
    clear_mappers()


async def publish(uow, event):
    client = MockClientSession()
    await send_event(uow, client, event)
    return client.sent[-1]


@pytest.mark.asyncio
async def test_sql_replaceable_keeps_latest(session_maker):
    uow = SqlAlchemyUOW(session_maker, Subscriptions())
    builder = EventBuilder.from_generated()

    old = builder.create_event("old", kind=EventKind.Metadata, created_at=100)
    new = builder.create_event("new", kind=EventKind.Metadata, created_at=200)

    assert (await publish(uow, old)).saved is True
    assert (await publish(uow, new)).saved is True

    async with uow:
        events = await uow.events.query(NostrFilter(kinds=[EventKind.Metadata]))

    assert [event.content for event in events] == ["new"]


@pytest.mark.asyncio
async def test_sql_vanish_erases_and_persists(session_maker):
    uow = SqlAlchemyUOW(session_maker, Subscriptions())
    builder = EventBuilder.from_generated()

    note = builder.create_event("erase me")
    wrap = builder.create_event(
        "ciphertext",
        kind=EventKind.GiftWrap,
        tags=[NostrTag("p", builder.pub_key, [])],
    )
    assert (await publish(uow, note)).saved is True
    assert (await publish(uow, wrap)).saved is True

    vanish = builder.create_event(
        "",
        kind=EventKind.VanishRequest,
        tags=[NostrTag("relay", "ALL_RELAYS", [])],
    )
    assert (await publish(uow, vanish)).saved is True

    async with uow:
        assert await uow.events.query(NostrFilter(ids=[note.id])) == []
        assert await uow.events.query(NostrFilter(ids=[wrap.id])) == []
        assert await uow.events.query(NostrFilter(ids=[vanish.id])) != []

    again = builder.create_event("again")
    result = await publish(uow, again)

    assert result.saved is False
    assert "vanish" in result.message
