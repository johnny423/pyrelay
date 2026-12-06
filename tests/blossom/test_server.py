import hashlib
import time
from urllib.parse import urlsplit

import pytest
import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer

from pyrelay.blossom.server import create_app
from pyrelay.blossom.storage import BlobStorage
from pyrelay.nostr.event_builder import EventBuilder
from pyrelay.relay.config import settings
from tests.blossom.helpers import blossom_auth_header, nip98_header


@pytest_asyncio.fixture
async def blossom(tmp_path, monkeypatch):
    storage = BlobStorage(tmp_path / "blobs", max_size=1024 * 1024)
    app = create_app(storage=storage)
    client = TestClient(TestServer(app))
    await client.start_server()
    base = str(client.make_url("/")).rstrip("/")
    monkeypatch.setattr(settings, "BLOSSOM_PUBLIC_URL", base)

    try:
        yield client, storage, base
    finally:
        await client.close()


def _hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


@pytest.mark.asyncio
async def test_blob_options_cors(blossom):
    client, _, _ = blossom
    sha256 = "a" * 64

    response = await client.options(f"/{sha256}")

    assert response.status == 204
    assert "GET" in response.headers["Allow"]
    assert "PUT" in response.headers["Allow"]
    assert "DELETE" in response.headers["Allow"]
    assert response.headers["Access-Control-Allow-Origin"] == "*"
    assert response.headers["Access-Control-Allow-Headers"] == "Authorization, *"


@pytest.mark.asyncio
async def test_nip98_upload_get_head_and_range(blossom):
    client, storage, base = blossom
    builder = EventBuilder.from_generated()
    content = b"hello blossom"
    sha256 = _hash(content)

    auth = nip98_header(builder, url=f"{base}/{sha256}", method="PUT")
    response = await client.put(
        f"/{sha256}",
        data=content,
        headers={"Content-Type": "text/plain", **auth},
    )

    assert response.status == 201
    descriptor = await response.json()
    assert descriptor["sha256"] == sha256
    assert descriptor["type"] == "text/plain"
    assert descriptor["url"] == f"{base}/{sha256}.txt"

    response = await client.get(f"/{sha256}")
    assert response.status == 200
    assert await response.read() == content
    assert response.headers["Content-Type"].startswith("text/plain")
    assert response.headers["Access-Control-Allow-Origin"] == "*"

    response = await client.head(f"/{sha256}")
    assert response.status == 200
    assert response.headers["Content-Length"] == str(len(content))
    assert response.headers["Accept-Ranges"] == "bytes"

    response = await client.get(f"/{sha256}.txt", headers={"Range": "bytes=1-4"})
    assert response.status == 206
    assert await response.read() == content[1:5]
    assert response.headers["Content-Range"] == f"bytes 1-4/{len(content)}"

    duplicate = await client.put(
        f"/{sha256}",
        data=content,
        headers={"Content-Type": "text/plain", **auth},
    )
    assert duplicate.status == 200
    metadata = await storage.get_metadata(sha256)
    assert metadata is not None
    assert metadata.owners == [builder.pub_key]


@pytest.mark.asyncio
async def test_nip98_upload_rejects_wrong_hash(blossom):
    client, storage, base = blossom
    builder = EventBuilder.from_generated()
    content = b"real content"
    wrong_hash = "0" * 64

    auth = nip98_header(builder, url=f"{base}/{wrong_hash}", method="PUT")
    response = await client.put(
        f"/{wrong_hash}", data=content, headers={"Content-Type": "text/plain", **auth}
    )

    assert response.status == 409
    assert await storage.get_metadata(_hash(content)) is None


@pytest.mark.asyncio
async def test_nip98_auth_checks(blossom):
    client, _, base = blossom
    builder = EventBuilder.from_generated()
    content = b"auth checks"
    sha256 = _hash(content)

    response = await client.put(f"/{sha256}", data=content)
    assert response.status == 401

    wrong_method = nip98_header(builder, url=f"{base}/{sha256}", method="GET")
    response = await client.put(
        f"/{sha256}",
        data=content,
        headers={"Content-Type": "text/plain", **wrong_method},
    )
    assert response.status == 401

    stale = nip98_header(
        builder,
        url=f"{base}/{sha256}",
        method="PUT",
        created_at=int(time.time()) - 600,
    )
    response = await client.put(
        f"/{sha256}", data=content, headers={"Content-Type": "text/plain", **stale}
    )
    assert response.status == 401

    payload = nip98_header(
        builder,
        url=f"{base}/{sha256}",
        method="PUT",
        payload="0" * 64,
    )
    response = await client.put(
        f"/{sha256}", data=content, headers={"Content-Type": "text/plain", **payload}
    )
    assert response.status == 401


@pytest.mark.asyncio
async def test_legacy_upload_head_and_limits(blossom):
    client, storage, base = blossom
    builder = EventBuilder.from_generated()
    content = b"legacy upload"
    sha256 = _hash(content)

    auth = nip98_header(builder, url=f"{base}/upload", method="HEAD")
    response = await client.head(
        "/upload",
        headers={
            "Authorization": auth["Authorization"],
            "X-SHA-256": sha256,
            "X-Content-Length": str(len(content)),
            "X-Content-Type": "text/plain",
        },
    )
    assert response.status == 200

    auth = nip98_header(builder, url=f"{base}/upload", method="PUT")
    response = await client.put(
        "/upload",
        data=content,
        headers={"Content-Type": "text/plain", **auth},
    )
    assert response.status == 201
    descriptor = await response.json()
    assert descriptor["sha256"] == sha256
    assert await storage.get_metadata(sha256) is not None

    response = await client.head("/upload", headers={"X-SHA-256": sha256})
    assert response.status == 411

    oversized = await client.head(
        "/upload",
        headers={
            "Authorization": auth["Authorization"],
            "X-SHA-256": sha256,
            "X-Content-Length": str(2 * 1024 * 1024),
            "X-Content-Type": "application/octet-stream",
        },
    )
    assert oversized.status == 413


@pytest.mark.asyncio
async def test_bud11_upload_list_and_delete(blossom):
    client, storage, base = blossom
    builder = EventBuilder.from_generated()
    content = b"bud11 blob"
    sha256 = _hash(content)

    auth = blossom_auth_header(builder, action="upload", blob_hash=sha256)
    response = await client.put(
        f"/{sha256}", data=content, headers={"Content-Type": "text/plain", **auth}
    )
    assert response.status == 201

    auth = blossom_auth_header(builder, action="list")
    response = await client.get(f"/list/{builder.pub_key}", headers=auth)
    assert response.status == 200
    listed = await response.json()
    assert [item["sha256"] for item in listed] == [sha256]

    auth = blossom_auth_header(builder, action="delete", blob_hash=sha256)
    response = await client.delete(f"/{sha256}", headers=auth)
    assert response.status == 200
    assert (await response.json())["status"] == "success"

    assert await storage.get_metadata(sha256) is None
    assert (await client.get(f"/{sha256}")).status == 404


@pytest.mark.asyncio
async def test_bud11_scope_checks(blossom):
    client, _, base = blossom
    builder = EventBuilder.from_generated()
    content = b"scope checks"
    sha256 = _hash(content)
    host = urlsplit(base).hostname

    no_hash = blossom_auth_header(builder, action="upload")
    response = await client.put(
        f"/{sha256}", data=content, headers={"Content-Type": "text/plain", **no_hash}
    )
    assert response.status == 401

    wrong_hash = blossom_auth_header(builder, action="upload", blob_hash="f" * 64)
    response = await client.put(
        f"/{sha256}", data=content, headers={"Content-Type": "text/plain", **wrong_hash}
    )
    assert response.status == 401

    expired = blossom_auth_header(
        builder,
        action="upload",
        blob_hash=sha256,
        expiration=int(time.time()) - 1,
        created_at=int(time.time()) - 10,
    )
    response = await client.put(
        f"/{sha256}", data=content, headers={"Content-Type": "text/plain", **expired}
    )
    assert response.status == 401

    wrong_server = blossom_auth_header(
        builder, action="upload", blob_hash=sha256, server="other.example"
    )
    response = await client.put(
        f"/{sha256}",
        data=content,
        headers={"Content-Type": "text/plain", **wrong_server},
    )
    assert response.status == 401

    valid_server = blossom_auth_header(
        builder, action="upload", blob_hash=sha256, server=host
    )
    response = await client.put(
        f"/{sha256}",
        data=content,
        headers={"Content-Type": "text/plain", **valid_server},
    )
    assert response.status == 201


@pytest.mark.asyncio
async def test_delete_owner_semantics_and_list_scope(blossom):
    client, _, base = blossom
    first = EventBuilder.from_generated()
    second = EventBuilder.from_generated()
    content = b"shared blob"
    sha256 = _hash(content)

    for builder in (first, second):
        auth = nip98_header(builder, url=f"{base}/{sha256}", method="PUT")
        response = await client.put(
            f"/{sha256}",
            data=content,
            headers={"Content-Type": "text/plain", **auth},
        )
        assert response.status in (200, 201)

    auth = blossom_auth_header(first, action="list")
    response = await client.get(f"/list/{first.pub_key}", headers=auth)
    assert response.status == 200
    assert len(await response.json()) == 1

    response = await client.get(f"/list/{second.pub_key}", headers=auth)
    assert response.status == 403

    auth = blossom_auth_header(first, action="delete", blob_hash=sha256)
    response = await client.delete(f"/{sha256}", headers=auth)
    assert response.status == 200
    assert (await client.get(f"/{sha256}")).status == 200

    auth = blossom_auth_header(second, action="delete", blob_hash=sha256)
    response = await client.delete(f"/{sha256}", headers=auth)
    assert response.status == 200
    assert (await client.get(f"/{sha256}")).status == 404


@pytest.mark.asyncio
async def test_unsupported_methods_and_missing_blob(blossom):
    client, _, _ = blossom
    sha256 = "b" * 64

    response = await client.post(f"/{sha256}")
    assert response.status == 405
    assert "POST" not in response.headers["Allow"]

    response = await client.get(f"/{sha256}")
    assert response.status == 404
    assert response.headers["Access-Control-Allow-Origin"] == "*"
