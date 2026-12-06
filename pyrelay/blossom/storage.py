import asyncio
import hashlib
import json
import mimetypes
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterable, Optional

import aiofiles

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class BlobError(Exception):
    status = 400


class BlobNotFound(BlobError):
    status = 404


class BlobTooLarge(BlobError):
    status = 413


class HashMismatch(BlobError):
    status = 409


class PayloadMismatch(BlobError):
    status = 401


class NotOwner(BlobError):
    status = 403


class BlobStorageError(BlobError):
    status = 500


@dataclass
class BlobMetadata:
    sha256: str
    size: int
    content_type: str
    uploaded: int
    owners: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "sha256": self.sha256,
            "size": self.size,
            "type": self.content_type,
            "uploaded": self.uploaded,
            "owners": list(self.owners),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "BlobMetadata":
        return cls(
            sha256=data["sha256"],
            size=int(data["size"]),
            content_type=data.get("type", "application/octet-stream"),
            uploaded=int(data["uploaded"]),
            owners=list(data.get("owners", [])),
        )


def _extension_for(content_type: str) -> str:
    extension = mimetypes.guess_extension(content_type or "")
    if extension is None:
        return ".bin"

    # mimetypes returns .jpe for image/jpeg on some systems.
    if extension == ".jpe":
        return ".jpg"
    return extension


def _normalise_content_type(content_type: Optional[str]) -> str:
    value = (content_type or "application/octet-stream").split(";", 1)[0]
    value = value.strip().lower()
    if not value or "/" not in value:
        return "application/octet-stream"
    return value


class BlobStorage:
    def __init__(self, root: Path, max_size: int) -> None:
        self.root = Path(root)
        self.max_size = max_size
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = asyncio.Lock()

    def blob_path(self, sha256: str) -> Path:
        return self.root / sha256

    def metadata_path(self, sha256: str) -> Path:
        return self.root / f"{sha256}.json"

    async def _read_metadata(self, sha256: str) -> Optional[BlobMetadata]:
        path = self.metadata_path(sha256)
        if not path.exists():
            return None

        try:
            async with aiofiles.open(path, "r", encoding="utf-8") as file:
                return BlobMetadata.from_dict(json.loads(await file.read()))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise BlobStorageError("stored blob metadata is invalid") from exc

    async def _write_metadata(self, metadata: BlobMetadata) -> None:
        temporary = self.root / f".metadata-{uuid.uuid4().hex}.tmp"
        async with aiofiles.open(temporary, "w", encoding="utf-8") as file:
            await file.write(json.dumps(metadata.to_dict(), ensure_ascii=False))

        await asyncio.to_thread(
            os.replace, temporary, self.metadata_path(metadata.sha256)
        )

    async def get_metadata(self, sha256: str) -> Optional[BlobMetadata]:
        sha256 = sha256.lower()
        if not SHA256_RE.fullmatch(sha256):
            return None

        metadata = await self._read_metadata(sha256)
        if metadata is None:
            return None
        if not self.blob_path(sha256).exists():
            return None
        return metadata

    async def store_stream(
        self,
        chunks: AsyncIterable[bytes],
        *,
        owner: str,
        expected_hash: Optional[str] = None,
        expected_payload: Optional[str] = None,
        content_type: Optional[str] = None,
        max_size: Optional[int] = None,
    ) -> tuple[BlobMetadata, bool]:
        max_size = self.max_size if max_size is None else max_size
        expected_hash = expected_hash.lower() if expected_hash else None
        expected_payload = expected_payload.lower() if expected_payload else None

        temporary = self.root / f".upload-{uuid.uuid4().hex}.tmp"
        hasher = hashlib.sha256()
        size = 0

        try:
            async with aiofiles.open(temporary, "wb") as file:
                async for chunk in chunks:
                    if not chunk:
                        continue

                    size += len(chunk)
                    if size > max_size:
                        raise BlobTooLarge(
                            f"blob exceeds the maximum size of {max_size} bytes"
                        )

                    hasher.update(chunk)
                    await file.write(chunk)

            sha256 = hasher.hexdigest()

            if expected_hash is not None and sha256 != expected_hash:
                raise HashMismatch("uploaded blob does not match the requested sha256")

            if expected_payload is not None and sha256 != expected_payload:
                raise PayloadMismatch(
                    "uploaded blob does not match the NIP-98 payload tag"
                )

            content_type = _normalise_content_type(content_type)

            async with self.lock:
                existing = await self._read_metadata(sha256)
                if existing is not None and self.blob_path(sha256).exists():
                    await asyncio.to_thread(temporary.unlink, missing_ok=True)
                    if owner not in existing.owners:
                        existing.owners.append(owner)
                        await self._write_metadata(existing)
                    return existing, False

                await asyncio.to_thread(os.replace, temporary, self.blob_path(sha256))

                if existing is None:
                    metadata = BlobMetadata(
                        sha256=sha256,
                        size=size,
                        content_type=content_type,
                        uploaded=int(time.time()),
                        owners=[owner],
                    )
                    created = True
                else:
                    existing.size = size
                    existing.content_type = content_type
                    existing.uploaded = int(time.time())
                    if owner not in existing.owners:
                        existing.owners.append(owner)
                    metadata = existing
                    created = True

                await self._write_metadata(metadata)
                return metadata, created

        except BaseException:
            await asyncio.to_thread(temporary.unlink, missing_ok=True)
            raise

    async def remove_owner(self, sha256: str, owner: str) -> bool:
        """Return True when the last owner was removed and the blob was deleted."""
        sha256 = sha256.lower()
        async with self.lock:
            metadata = await self._read_metadata(sha256)
            if metadata is None:
                raise BlobNotFound("blob not found")
            if owner not in metadata.owners:
                raise NotOwner("only an owner may delete this blob")

            metadata.owners.remove(owner)
            if metadata.owners:
                await self._write_metadata(metadata)
                return False

            await asyncio.to_thread(self.blob_path(sha256).unlink, missing_ok=True)
            await asyncio.to_thread(self.metadata_path(sha256).unlink, missing_ok=True)
            return True

    async def list_for_owner(
        self,
        owner: str,
        *,
        cursor: Optional[str] = None,
        limit: int = 100,
    ) -> list[BlobMetadata]:
        async with self.lock:
            paths = await asyncio.to_thread(lambda: sorted(self.root.glob("*.json")))

            metadata_items = []
            for path in paths:
                try:
                    async with aiofiles.open(path, "r", encoding="utf-8") as file:
                        metadata = BlobMetadata.from_dict(json.loads(await file.read()))
                except (OSError, ValueError, KeyError, TypeError):
                    continue

                if (
                    owner in metadata.owners
                    and self.blob_path(metadata.sha256).exists()
                ):
                    metadata_items.append(metadata)

        metadata_items.sort(key=lambda item: (item.uploaded, item.sha256), reverse=True)

        if cursor:
            for index, item in enumerate(metadata_items):
                if item.sha256 == cursor.lower():
                    metadata_items = metadata_items[index + 1 :]
                    break

        return metadata_items[:limit]

    @staticmethod
    def descriptor(metadata: BlobMetadata, base_url: str) -> dict:
        url = (
            f"{base_url.rstrip('/')}/{metadata.sha256}"
            f"{_extension_for(metadata.content_type)}"
        )
        return {
            "url": url,
            "sha256": metadata.sha256,
            "size": metadata.size,
            "type": metadata.content_type,
            "uploaded": metadata.uploaded,
            "nip94": [
                ["url", url],
                ["m", metadata.content_type],
                ["x", metadata.sha256],
                ["ox", metadata.sha256],
                ["size", str(metadata.size)],
            ],
        }
