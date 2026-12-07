import hashlib

import pytest

from pyrelay.blossom.storage import (
    BlobStorage,
    BlobTooLarge,
    HashMismatch,
    NotOwner,
    PayloadMismatch,
)


async def _chunks(*values: bytes):
    for value in values:
        yield value


@pytest.mark.asyncio
async def test_store_and_get_blob(tmp_path):
    storage = BlobStorage(tmp_path / "blobs", max_size=1024)
    content = b"hello blossom"
    sha256 = hashlib.sha256(content).hexdigest()

    metadata, created = await storage.store_stream(
        _chunks(content),
        owner="a" * 64,
        content_type="text/plain; charset=utf-8",
    )

    assert created is True
    assert metadata.sha256 == sha256
    assert metadata.size == len(content)
    assert metadata.content_type == "text/plain"
    assert metadata.owners == ["a" * 64]

    stored = await storage.get_metadata(sha256)
    assert stored is not None
    assert storage.blob_path(sha256).read_bytes() == content

    descriptor = storage.descriptor(metadata, "https://blossom.example")
    assert descriptor["url"] == f"https://blossom.example/{sha256}.txt"
    assert descriptor["sha256"] == sha256
    assert descriptor["size"] == len(content)
    assert ["x", sha256] in descriptor["nip94"]


@pytest.mark.asyncio
async def test_duplicate_upload_adds_owner(tmp_path):
    storage = BlobStorage(tmp_path / "blobs", max_size=1024)
    content = b"same blob"
    sha256 = hashlib.sha256(content).hexdigest()

    first, created = await storage.store_stream(
        _chunks(content), owner="a" * 64, content_type="text/plain"
    )
    second, created_again = await storage.store_stream(
        _chunks(content), owner="b" * 64, content_type="text/plain"
    )

    assert created is True
    assert created_again is False
    assert first.sha256 == second.sha256 == sha256
    assert second.owners == ["a" * 64, "b" * 64]


@pytest.mark.asyncio
async def test_delete_removes_owner_then_blob(tmp_path):
    storage = BlobStorage(tmp_path / "blobs", max_size=1024)
    content = b"delete me"
    sha256 = hashlib.sha256(content).hexdigest()

    await storage.store_stream(_chunks(content), owner="a" * 64)
    await storage.store_stream(_chunks(content), owner="b" * 64)

    assert await storage.remove_owner(sha256, "a" * 64) is False
    assert await storage.get_metadata(sha256) is not None

    assert await storage.remove_owner(sha256, "b" * 64) is True
    assert await storage.get_metadata(sha256) is None
    assert not storage.blob_path(sha256).exists()
    assert not storage.metadata_path(sha256).exists()


@pytest.mark.asyncio
async def test_delete_requires_owner(tmp_path):
    storage = BlobStorage(tmp_path / "blobs", max_size=1024)
    content = b"not yours"
    sha256 = hashlib.sha256(content).hexdigest()

    await storage.store_stream(_chunks(content), owner="a" * 64)

    with pytest.raises(NotOwner):
        await storage.remove_owner(sha256, "b" * 64)


@pytest.mark.asyncio
async def test_store_rejects_too_large_and_keeps_no_file(tmp_path):
    storage = BlobStorage(tmp_path / "blobs", max_size=4)

    with pytest.raises(BlobTooLarge):
        await storage.store_stream(_chunks(b"12345"), owner="a" * 64)

    assert not list((tmp_path / "blobs").glob("*"))


@pytest.mark.asyncio
async def test_store_rejects_hash_and_payload_mismatch(tmp_path):
    storage = BlobStorage(tmp_path / "blobs", max_size=1024)
    content = b"hash me"

    with pytest.raises(HashMismatch):
        await storage.store_stream(
            _chunks(content), owner="a" * 64, expected_hash="0" * 64
        )

    with pytest.raises(PayloadMismatch):
        await storage.store_stream(
            _chunks(content), owner="a" * 64, expected_payload="0" * 64
        )

    assert not list((tmp_path / "blobs").glob("*"))


@pytest.mark.asyncio
async def test_list_for_owner_and_cursor(tmp_path):
    storage = BlobStorage(tmp_path / "blobs", max_size=1024)

    for index in range(3):
        await storage.store_stream(
            _chunks(f"blob-{index}".encode()), owner="a" * 64, content_type="text/plain"
        )

    first_page = await storage.list_for_owner("a" * 64, limit=2)
    assert len(first_page) == 2

    second_page = await storage.list_for_owner(
        "a" * 64, cursor=first_page[-1].sha256, limit=2
    )
    assert len(second_page) == 1
    assert second_page[0].sha256 not in {item.sha256 for item in first_page}

    other_owner = await storage.list_for_owner("b" * 64)
    assert other_owner == []
