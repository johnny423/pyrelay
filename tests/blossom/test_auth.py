import time

import pytest

from pyrelay.blossom.auth import AuthError, validate_blossom_token
from pyrelay.nip98 import Nip98Error, parse_authorization_header, validate_nip98
from pyrelay.nostr.event import EventKind
from pyrelay.nostr.event_builder import EventBuilder
from tests.blossom.helpers import blossom_auth_event, encode_auth_event, nip98_event


def test_parse_nip98_authorization_header():
    builder = EventBuilder.from_generated()
    event = nip98_event(builder, url="https://example.com/a", method="GET")

    parsed = parse_authorization_header(f"Nostr {encode_auth_event(event)}")

    assert parsed.id == event.id
    assert parsed.pubkey == builder.pub_key


def test_parse_rejects_bad_scheme():
    with pytest.raises(Nip98Error):
        parse_authorization_header("Bearer abc")


def test_parse_rejects_bad_base64():
    with pytest.raises(Nip98Error):
        parse_authorization_header("Nostr not-base64!")


def test_parse_rejects_invalid_signature():
    builder = EventBuilder.from_generated()
    event = nip98_event(builder, url="https://example.com/a", method="GET")
    event.content = "tampered"

    with pytest.raises(Nip98Error, match="signature"):
        parse_authorization_header(f"Nostr {encode_auth_event(event)}")


def test_validate_nip98_success():
    builder = EventBuilder.from_generated()
    now = int(time.time())
    event = nip98_event(
        builder,
        url="https://example.com/blob?x=1",
        method="PUT",
        payload="a" * 64,
        created_at=now,
    )

    auth = validate_nip98(
        event, url="https://example.com/blob?x=1", method="PUT", now=now
    )

    assert auth.pubkey == builder.pub_key
    assert auth.payload == "a" * 64


@pytest.mark.parametrize(
    "url,method,now,message",
    [
        ("https://example.com/other", "PUT", None, "URL"),
        ("https://example.com/blob", "GET", None, "method"),
        ("https://example.com/blob", "PUT", 0, "timestamp"),
    ],
)
def test_validate_nip98_failures(url, method, now, message):
    builder = EventBuilder.from_generated()
    current = int(time.time())
    event = nip98_event(
        builder,
        url="https://example.com/blob",
        method="PUT",
        created_at=current,
    )

    with pytest.raises(Nip98Error, match=message):
        validate_nip98(
            event,
            url=url,
            method=method,
            now=current if now is None else now,
        )


def test_validate_nip98_rejects_bad_payload_tag():
    builder = EventBuilder.from_generated()
    event = nip98_event(
        builder,
        url="https://example.com/blob",
        method="PUT",
        payload="not-a-hash",
    )

    with pytest.raises(Nip98Error, match="payload"):
        validate_nip98(
            event,
            url="https://example.com/blob",
            method="PUT",
            now=event.created_at,
        )


def test_validate_blossom_token_success():
    builder = EventBuilder.from_generated()
    now = int(time.time())
    event = blossom_auth_event(
        builder,
        action="upload",
        blob_hash="b" * 64,
        expiration=now + 600,
        created_at=now,
    )

    auth = validate_blossom_token(
        event,
        action="upload",
        host="blossom.example",
        blob_hash="b" * 64,
        now=now,
    )

    assert auth.pubkey == builder.pub_key
    assert auth.scheme == "blossom"


def test_validate_blossom_token_scopes():
    builder = EventBuilder.from_generated()
    now = int(time.time())
    event = blossom_auth_event(
        builder,
        action="delete",
        blob_hash="c" * 64,
        expiration=now + 600,
        created_at=now,
    )

    with pytest.raises(AuthError, match="does not allow"):
        validate_blossom_token(
            event, action="upload", host=None, blob_hash="c" * 64, now=now
        )

    with pytest.raises(AuthError, match="not scoped"):
        validate_blossom_token(
            event, action="delete", host=None, blob_hash="d" * 64, now=now
        )


@pytest.mark.parametrize(
    "server,host",
    [("other.example", "blossom.example"), ("blossom.example", "other.example")],
)
def test_validate_blossom_server_tag(server, host):
    builder = EventBuilder.from_generated()
    now = int(time.time())
    event = blossom_auth_event(
        builder,
        action="list",
        expiration=now + 600,
        server=server,
        created_at=now,
    )

    if server == host:
        assert (
            validate_blossom_token(event, action="list", host=host, now=now).pubkey
            == builder.pub_key
        )
    else:
        with pytest.raises(AuthError, match="not valid for this server"):
            validate_blossom_token(event, action="list", host=host, now=now)


def test_validate_blossom_token_expired_and_future():
    builder = EventBuilder.from_generated()
    now = int(time.time())
    expired = blossom_auth_event(
        builder,
        action="list",
        expiration=now - 1,
        created_at=now - 10,
    )
    future = blossom_auth_event(
        builder,
        action="list",
        expiration=now + 600,
        created_at=now + 120,
    )

    with pytest.raises(AuthError, match="expired"):
        validate_blossom_token(expired, action="list", host=None, now=now)
    with pytest.raises(AuthError, match="not valid yet"):
        validate_blossom_token(future, action="list", host=None, now=now)


def test_validate_blossom_wrong_kind():
    builder = EventBuilder.from_generated()
    event = builder.create_event("", kind=EventKind.HttpAuth)

    with pytest.raises(AuthError, match="24242"):
        validate_blossom_token(event, action="list", host=None)


def test_relay_rejects_authorization_event_kinds():
    from pyrelay.nostr.event_builder import EventBuilder
    from pyrelay.relay.bootstrap import get_uow_factory
    from pyrelay.relay.client_session import BaseClientSession
    from pyrelay.relay.handlers.send_event_handler import send_event

    class MockClient(BaseClientSession):
        def __init__(self):
            super().__init__()
            self.sent = []

        async def send(self, message):
            self.sent.append(message)

    async def run():
        uow = get_uow_factory(in_memory=True)()
        builder = EventBuilder.from_generated()
        client = MockClient()

        for kind in (EventKind.HttpAuth, EventKind.BlossomAuth):
            event = builder.create_event(
                "", kind=kind, created_at=int(__import__("time").time())
            )
            await send_event(uow, client, event)
            result = client.sent[-1]
            assert result.saved is False
            assert "authentication events cannot be published" in result.message

    import asyncio

    asyncio.get_event_loop().run_until_complete(run())
