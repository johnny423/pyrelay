import base64
import hashlib
import json
import time

import pytest
import pytest_asyncio
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer

from pyrelay.blossom.storage import BlobStorage
from pyrelay.nip96.server import create_app
from pyrelay.nostr.event import EventKind, NostrTag
from pyrelay.nostr.event_builder import EventBuilder
from pyrelay.relay.config import settings


def encode_auth_event(event) -> str:
    raw = json.dumps(event.dict()).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def nip98_header(builder, *, url, method, payload=None, created_at=None):
    tags = [
        NostrTag("u", url, []),
        NostrTag("method", method, []),
    ]
    if payload is not None:
        tags.append(NostrTag("payload", payload, []))

    event = builder.create_event(
        "",
        kind=EventKind.HttpAuth,
        tags=tags,
        created_at=created_at,
    )
    return {"Authorization": f"Nostr {encode_auth_event(event)}"}


@pytest_asyncio.fixture
async def nip96(tmp_path, monkeypatch):
    storage = BlobStorage(tmp_path / "blobs", max_size=1024 * 1024)
    app = create_app(storage=storage)
    client = TestClient(TestServer(app))
    await client.start_server()
    base = str(client.make_url("/")).rstrip("/")
    monkeypatch.setattr(settings, "NIP96_PUBLIC_URL", base)

    try:
        yield client, storage, base
    finally:
        await client.close()


def _hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


@pytest.mark.asyncio
async def test_nip96_info(nip96):
    client, _, base = nip96

    response = await client.get("/.well-known/nostr/nip96.json")
    assert response.status == 200
    data = await response.json()
    assert data["api_url"] == f"{base}/"
    assert data["download_url"] == f"{base}/"
    assert 98 in data["supported_nips"]


@pytest.mark.asyncio
async def test_nip96_upload_download(nip96):
    client, storage, base = nip96
    builder = EventBuilder.from_generated()
    content = b"hello nip96"
    sha256 = _hash(content)

    auth = nip98_header(builder, url=f"{base}/", method="POST", payload=sha256)

    form = FormData()
    form.add_field("file", content, filename="test.txt", content_type="text/plain")

    response = await client.post(
        "/",
        data=form,
        headers={**auth},
    )
    assert response.status == 201
    body = await response.json()
    assert body["status"] == "success"
    assert body["nip94_event"]["tags"][0] == ["url", f"{base}/{sha256}.txt"]
    assert body["nip94_event"]["tags"][1] == ["ox", sha256]

    response = await client.get(f"/{sha256}")
    assert response.status == 200
    assert await response.read() == content

    response = await client.head(f"/{sha256}")
    assert response.status == 200
    assert response.headers["Content-Length"] == str(len(content))


@pytest.mark.asyncio
async def test_nip96_upload_payload_mismatch(nip96):
    client, _, base = nip96
    builder = EventBuilder.from_generated()
    content = b"mismatch"

    auth = nip98_header(builder, url=f"{base}/", method="POST", payload="0" * 64)

    form = FormData()
    form.add_field("file", content, filename="test.txt")

    response = await client.post(
        "/",
        data=form,
        headers={**auth},
    )
    assert response.status == 403


@pytest.mark.asyncio
async def test_nip96_upload_without_auth(nip96):
    client, _, _ = nip96

    form = FormData()
    form.add_field("file", b"x", filename="x.txt")

    response = await client.post("/", data=form)
    assert response.status == 401


@pytest.mark.asyncio
async def test_nip96_delete(nip96):
    client, storage, base = nip96
    builder = EventBuilder.from_generated()
    content = b"delete me"
    sha256 = _hash(content)

    form = FormData()
    form.add_field("file", content, filename="test.txt")

    auth = nip98_header(builder, url=f"{base}/", method="POST")
    response = await client.post(
        "/",
        data=form,
        headers={**auth},
    )
    assert response.status == 201

    auth = nip98_header(builder, url=f"{base}/{sha256}", method="DELETE")
    response = await client.delete(f"/{sha256}", headers={**auth})
    assert response.status == 200
    assert (await response.json())["status"] == "success"

    assert await storage.get_metadata(sha256) is None
    assert (await client.get(f"/{sha256}")).status == 404


@pytest.mark.asyncio
async def test_nip96_delete_not_owner(nip96):
    client, _, base = nip96
    builder = EventBuilder.from_generated()
    other = EventBuilder.from_generated()
    content = b"shared"
    sha256 = _hash(content)

    form = FormData()
    form.add_field("file", content, filename="test.txt")

    auth = nip98_header(builder, url=f"{base}/", method="POST")
    response = await client.post(
        "/",
        data=form,
        headers={**auth},
    )
    assert response.status == 201

    auth = nip98_header(other, url=f"{base}/{sha256}", method="DELETE")
    response = await client.delete(f"/{sha256}", headers={**auth})
    assert response.status == 403


@pytest.mark.asyncio
async def test_nip96_list(nip96):
    client, _, base = nip96
    builder = EventBuilder.from_generated()

    for index in range(3):
        content = f"blob {index}".encode()
        form = FormData()
        form.add_field("file", content, filename=f"{index}.txt")

        auth = nip98_header(builder, url=f"{base}/", method="POST")
        response = await client.post(
            "/",
            data=form,
            headers={**auth},
        )
        assert response.status == 201

    auth = nip98_header(builder, url=f"{base}/?page=0&count=2", method="GET")
    response = await client.get("/?page=0&count=2", headers={**auth})
    assert response.status == 200
    data = await response.json()
    assert data["page"] == 0
    assert data["count"] == 2
    assert data["total"] == 3
    assert len(data["files"]) == 2


@pytest.mark.asyncio
async def test_nip96_list_without_auth(nip96):
    client, _, _ = nip96

    response = await client.get("/")
    assert response.status == 401


@pytest.mark.asyncio
async def test_nip96_unsupported_methods(nip96):
    client, _, _ = nip96

    response = await client.put("/")
    assert response.status == 405

    response = await client.get("/nonexistent")
    assert response.status == 404
