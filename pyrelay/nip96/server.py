"""NIP-96 HTTP File Storage server (deprecated, use NIP-B7/Blossom)."""

import base64
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Iterable, Optional

from aiohttp import web

from pyrelay.blossom.auth import AuthError, authenticate_request
from pyrelay.blossom.storage import BlobError, BlobMetadata, BlobStorage
from pyrelay.nostr.event import EventKind, NostrTag
from pyrelay.relay.config import settings

API_METHODS = ("POST", "GET", "HEAD", "DELETE", "OPTIONS")
BLOB_ROUTE = r"/{sha256:[0-9a-fA-F]{64}(?:\.[A-Za-z0-9]+)?}"


class ApiError(Exception):
    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


def _error(status: int, reason: str) -> web.Response:
    return web.Response(status=status, text=reason, headers={"X-Reason": reason})


def _options(methods: Iterable[str]) -> web.Response:
    allowed = ", ".join(methods)
    return web.Response(
        status=204,
        headers={
            "Allow": allowed,
            "Access-Control-Allow-Methods": allowed,
            "Access-Control-Allow-Headers": "Authorization, *",
            "Access-Control-Expose-Headers": "Allow, X-Reason",
            "Access-Control-Allow-Origin": "*",
        },
    )


def _method_not_allowed(methods: Iterable[str]) -> web.Response:
    allowed = ", ".join(methods)
    return web.Response(
        status=405,
        text="method not allowed",
        headers={
            "Allow": allowed,
            "X-Reason": "method not allowed",
            "Access-Control-Allow-Origin": "*",
        },
    )


@web.middleware
async def cors_middleware(request: web.Request, handler):
    try:
        response = await handler(request)
    except web.HTTPException as exc:
        response = exc

    response.headers.setdefault("Access-Control-Allow-Origin", "*")
    response.headers.setdefault("Access-Control-Allow-Headers", "Authorization, *")
    response.headers.setdefault("Access-Control-Expose-Headers", "Allow, X-Reason")
    if response.status >= 400 and "X-Reason" not in response.headers:
        response.headers["X-Reason"] = response.reason or "request failed"

    return response


@web.middleware
async def error_middleware(request: web.Request, handler):
    try:
        return await handler(request)
    except ApiError as exc:
        return _error(exc.status, exc.reason)
    except AuthError as exc:
        return _error(exc.status, exc.reason)
    except BlobError as exc:
        return _error(exc.status, str(exc))


def _public_base_url(request: web.Request) -> str:
    configured = settings.NIP96_PUBLIC_URL
    if configured:
        return configured.rstrip("/")

    return f"{request.scheme}://{request.host}".rstrip("/")


def _parse_hash(segment: str, *, allow_extension: bool) -> str:
    pattern = (
        r"([0-9a-fA-F]{64})(?:\.[A-Za-z0-9]+)?"
        if allow_extension
        else r"([0-9a-fA-F]{64})"
    )
    match = re.fullmatch(pattern, segment)
    if match is None:
        raise ApiError(400, "invalid sha256 path")
    return match.group(1).lower()


def _require_auth(request: web.Request, blob_hash: Optional[str] = None):
    return authenticate_request(
        request,
        public_url=_public_base_url(request),
        action=None,
        blob_hash=blob_hash,
    )


def _nip94_descriptor(metadata: BlobMetadata, base_url: str) -> dict:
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
    }


def _extension_for(content_type: str) -> str:
    import mimetypes

    extension = mimetypes.guess_extension(content_type or "")
    if extension is None:
        return ".bin"
    if extension == ".jpe":
        return ".jpg"
    return extension


async def nip96_info(request: web.Request) -> web.Response:
    base_url = _public_base_url(request)
    return web.json_response(
        {
            "api_url": f"{base_url}/",
            "download_url": f"{base_url}/",
            "supported_nips": [98],
            "content_types": ["*"],
        }
    )


async def upload_file(request: web.Request) -> web.Response:
    storage: BlobStorage = request.app["storage"]

    auth = await _require_auth(request)

    post = await request.post()

    file_field = post.get("file")
    if file_field is None:
        raise ApiError(400, "file field is required")

    caption = post.get("caption", "") or ""
    content_type = (
        post.get("content_type", "")
        or file_field.content_type
        or "application/octet-stream"
    )

    # file_field is a TemporaryFileUpload or similar; read its contents
    file_field.file.seek(0)
    raw = file_field.file.read()
    size = len(raw)

    if size > storage.max_size:
        raise ApiError(413, "file size exceeds limit")

    sha256 = hashlib.sha256(raw).hexdigest()

    if auth.payload is not None and auth.payload.lower() != sha256:
        raise ApiError(403, "file hash does not match Authorization payload tag")

    owner = auth.pubkey

    async def _chunks():
        yield raw

    metadata, created = await storage.store_stream(
        _chunks(),
        owner=owner,
        expected_hash=None,
        expected_payload=None,
        content_type=content_type,
    )

    base_url = _public_base_url(request)
    descriptor = _nip94_descriptor(metadata, base_url)

    nip94_event = {
        "tags": [
            ["url", descriptor["url"]],
            ["ox", sha256],
            ["x", sha256],
            ["m", content_type],
        ],
        "content": caption,
    }

    return web.json_response(
        {
            "status": "success",
            "message": "Upload successful.",
            "nip94_event": nip94_event,
        },
        status=201 if created else 200,
    )


async def download_blob(request: web.Request) -> web.StreamResponse:
    storage: BlobStorage = request.app["storage"]
    sha256 = _parse_hash(request.match_info["sha256"], allow_extension=True)

    metadata = await storage.get_metadata(sha256)
    if metadata is None:
        raise ApiError(404, "blob not found")

    headers = {
        "Content-Type": metadata.content_type,
        "Content-Length": str(metadata.size),
        "Accept-Ranges": "bytes",
        "Access-Control-Allow-Origin": "*",
    }
    return web.FileResponse(storage.blob_path(sha256), headers=headers)


async def head_blob(request: web.Request) -> web.Response:
    storage: BlobStorage = request.app["storage"]
    sha256 = _parse_hash(request.match_info["sha256"], allow_extension=True)

    metadata = await storage.get_metadata(sha256)
    if metadata is None:
        raise ApiError(404, "blob not found")

    return web.Response(
        status=200,
        headers={
            "Content-Type": metadata.content_type,
            "Content-Length": str(metadata.size),
            "Accept-Ranges": "bytes",
            "Access-Control-Allow-Origin": "*",
        },
    )


async def delete_blob(request: web.Request) -> web.Response:
    storage: BlobStorage = request.app["storage"]
    sha256 = _parse_hash(request.match_info["sha256"], allow_extension=True)

    auth = await _require_auth(request, sha256)
    await storage.remove_owner(sha256, auth.pubkey)

    return web.json_response({"status": "success", "message": "File deleted."})


async def list_blobs(request: web.Request) -> web.Response:
    storage: BlobStorage = request.app["storage"]
    auth = await _require_auth(request)

    try:
        page = int(request.query.get("page", "0"))
    except ValueError as exc:
        raise ApiError(400, "page must be an integer") from exc

    try:
        count = int(request.query.get("count", "20"))
    except ValueError as exc:
        raise ApiError(400, "count must be an integer") from exc

    if page < 0:
        raise ApiError(400, "page must be non-negative")
    if count < 1:
        raise ApiError(400, "count must be positive")

    count = min(count, 100)

    metadata_items = await storage.list_for_owner(auth.pubkey, limit=1000)
    start = page * count
    page_items = metadata_items[start : start + count]

    base_url = _public_base_url(request)
    files = []
    for item in page_items:
        descriptor = _nip94_descriptor(item, base_url)
        files.append(
            {
                "tags": [
                    ["ox", item.sha256],
                    ["x", item.sha256],
                    ["size", str(item.size)],
                    ["m", item.content_type],
                    ["url", descriptor["url"]],
                ],
                "content": "",
                "created_at": item.uploaded,
            }
        )

    return web.json_response(
        {
            "count": len(page_items),
            "total": len(metadata_items),
            "page": page,
            "files": files,
        }
    )


async def options_api(request: web.Request) -> web.Response:
    return _options(API_METHODS)


async def options_blob(request: web.Request) -> web.Response:
    return _options(("GET", "HEAD", "DELETE", "OPTIONS"))


async def api_method_not_allowed(request: web.Request) -> web.Response:
    return _method_not_allowed(API_METHODS)


async def blob_method_not_allowed(request: web.Request) -> web.Response:
    return _method_not_allowed(("GET", "HEAD", "DELETE", "OPTIONS"))


def create_app(storage: Optional[BlobStorage] = None) -> web.Application:
    if storage is None:
        storage = BlobStorage(
            Path(settings.BLOSSOM_DATA_DIR), settings.BLOSSOM_MAX_BLOB_SIZE
        )

    app = web.Application(
        middlewares=[cors_middleware, error_middleware],
        client_max_size=settings.BLOSSOM_MAX_BLOB_SIZE + 1024 * 1024,
    )
    app["storage"] = storage

    app.router.add_get("/.well-known/nostr/nip96.json", nip96_info)
    app.router.add_route("OPTIONS", "/", options_api)
    app.router.add_post("/", upload_file)
    app.router.add_get("/", list_blobs)
    app.router.add_route("*", "/", api_method_not_allowed)

    app.router.add_route("OPTIONS", BLOB_ROUTE, options_blob)
    app.router.add_get(BLOB_ROUTE, download_blob)
    app.router.add_head(BLOB_ROUTE, head_blob)
    app.router.add_delete(BLOB_ROUTE, delete_blob)
    app.router.add_route("*", BLOB_ROUTE, blob_method_not_allowed)

    return app


def main() -> None:
    web.run_app(
        create_app(),
        host=settings.NIP96_HOST,
        port=settings.NIP96_PORT,
    )


if __name__ == "__main__":
    main()
