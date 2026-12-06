import re
from pathlib import Path
from typing import Iterable, Optional

from aiohttp import web

from pyrelay.blossom.auth import AuthError, authenticate_request
from pyrelay.blossom.storage import BlobError, BlobMetadata, BlobStorage
from pyrelay.relay.config import settings

BLOB_METHODS = ("GET", "HEAD", "PUT", "DELETE", "OPTIONS")
UPLOAD_METHODS = ("PUT", "HEAD", "OPTIONS")
LIST_METHODS = ("GET", "OPTIONS")

BLOB_ROUTE = r"/{blob:[0-9a-fA-F]{64}(?:\.[A-Za-z0-9]+)?}"
PUBKEY_ROUTE = r"/list/{pubkey:[0-9a-fA-F]{64}}"
STORAGE_KEY: web.AppKey[BlobStorage] = web.AppKey("storage", BlobStorage)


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
    configured = settings.BLOSSOM_PUBLIC_URL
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


def _parse_optional_header_hash(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None

    value = value.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ApiError(400, "invalid X-SHA-256 header")
    return value


def _require_auth(request: web.Request, action: str, blob_hash: Optional[str] = None):
    return authenticate_request(
        request,
        public_url=_public_base_url(request),
        action=action,
        blob_hash=blob_hash,
    )


async def _store_request(
    request: web.Request,
    storage: BlobStorage,
    *,
    owner: str,
    expected_hash: Optional[str],
    expected_payload: Optional[str],
) -> tuple[BlobMetadata, bool]:
    if request.content_length is None:
        raise ApiError(411, "Content-Length is required")

    if request.content_length > storage.max_size:
        raise ApiError(
            413, f"blob exceeds the maximum size of {storage.max_size} bytes"
        )

    return await storage.store_stream(
        request.content.iter_chunked(64 * 1024),
        owner=owner,
        expected_hash=expected_hash,
        expected_payload=expected_payload,
        content_type=request.headers.get("Content-Type"),
    )


async def get_blob(request: web.Request) -> web.StreamResponse:
    storage: BlobStorage = request.app[STORAGE_KEY]
    sha256 = _parse_hash(request.match_info["blob"], allow_extension=True)

    metadata = await storage.get_metadata(sha256)
    if metadata is None:
        raise ApiError(404, "blob not found")

    headers = {
        "Content-Type": metadata.content_type,
        "Content-Length": str(metadata.size),
        "Accept-Ranges": "bytes",
    }
    return web.FileResponse(storage.blob_path(sha256), headers=headers)


async def head_blob(request: web.Request) -> web.Response:
    storage: BlobStorage = request.app[STORAGE_KEY]
    sha256 = _parse_hash(request.match_info["blob"], allow_extension=True)

    metadata = await storage.get_metadata(sha256)
    if metadata is None:
        raise ApiError(404, "blob not found")

    return web.Response(
        status=200,
        headers={
            "Content-Type": metadata.content_type,
            "Content-Length": str(metadata.size),
            "Accept-Ranges": "bytes",
        },
    )


async def put_blob(request: web.Request) -> web.Response:
    storage: BlobStorage = request.app[STORAGE_KEY]
    sha256 = _parse_hash(request.match_info["blob"], allow_extension=False)

    if request.query.getall("url", []):
        raise ApiError(400, "url query parameters are not supported by PUT")

    auth = await _require_auth(request, "upload", sha256)
    metadata, created = await _store_request(
        request,
        storage,
        owner=auth.pubkey,
        expected_hash=sha256,
        expected_payload=auth.payload,
    )

    return web.json_response(
        storage.descriptor(metadata, _public_base_url(request)),
        status=201 if created else 200,
    )


async def upload_legacy(request: web.Request) -> web.Response:
    storage: BlobStorage = request.app[STORAGE_KEY]
    expected_hash = _parse_optional_header_hash(request.headers.get("X-SHA-256"))

    auth = await _require_auth(request, "upload", expected_hash)
    metadata, created = await _store_request(
        request,
        storage,
        owner=auth.pubkey,
        expected_hash=expected_hash,
        expected_payload=auth.payload,
    )

    return web.json_response(
        storage.descriptor(metadata, _public_base_url(request)),
        status=201 if created else 200,
    )


async def head_upload(request: web.Request) -> web.Response:
    storage: BlobStorage = request.app[STORAGE_KEY]
    sha256 = _parse_optional_header_hash(request.headers.get("X-SHA-256"))
    if sha256 is None:
        raise ApiError(400, "X-SHA-256 header is required")

    length_header = request.headers.get("X-Content-Length")
    if length_header is None:
        raise ApiError(411, "X-Content-Length header is required")

    try:
        length = int(length_header)
    except ValueError as exc:
        raise ApiError(400, "X-Content-Length must be an integer") from exc

    if length < 0:
        raise ApiError(400, "X-Content-Length must be non-negative")

    content_type = request.headers.get("X-Content-Type")
    if not content_type or "/" not in content_type:
        raise ApiError(400, "a valid X-Content-Type header is required")

    if length > storage.max_size:
        raise ApiError(
            413, f"blob exceeds the maximum size of {storage.max_size} bytes"
        )

    await _require_auth(request, "upload", sha256)
    return web.Response(status=200)


async def delete_blob(request: web.Request) -> web.Response:
    storage: BlobStorage = request.app[STORAGE_KEY]
    sha256 = _parse_hash(request.match_info["blob"], allow_extension=True)

    auth = await _require_auth(request, "delete", sha256)
    await storage.remove_owner(sha256, auth.pubkey)

    return web.json_response({"status": "success", "message": "Blob deleted."})


async def list_blobs(request: web.Request) -> web.Response:
    storage: BlobStorage = request.app[STORAGE_KEY]
    pubkey = request.match_info["pubkey"].lower()
    auth = await _require_auth(request, "list")

    if auth.pubkey != pubkey:
        raise ApiError(403, "you may only list your own blobs")

    try:
        limit = int(request.query.get("limit", "100"))
    except ValueError as exc:
        raise ApiError(400, "limit must be an integer") from exc

    if limit < 1:
        raise ApiError(400, "limit must be positive")
    limit = min(limit, 500)

    cursor = request.query.get("cursor")
    metadata_items = await storage.list_for_owner(pubkey, cursor=cursor, limit=limit)

    base_url = _public_base_url(request)
    return web.json_response(
        [storage.descriptor(item, base_url) for item in metadata_items]
    )


async def options_blob(request: web.Request) -> web.Response:
    return _options(BLOB_METHODS)


async def options_upload(request: web.Request) -> web.Response:
    return _options(UPLOAD_METHODS)


async def options_list(request: web.Request) -> web.Response:
    return _options(LIST_METHODS)


async def blob_method_not_allowed(request: web.Request) -> web.Response:
    return _method_not_allowed(BLOB_METHODS)


async def upload_method_not_allowed(request: web.Request) -> web.Response:
    return _method_not_allowed(UPLOAD_METHODS)


async def list_method_not_allowed(request: web.Request) -> web.Response:
    return _method_not_allowed(LIST_METHODS)


async def health(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok", "software": "pyrelay-blossom"})


def create_app(storage: Optional[BlobStorage] = None) -> web.Application:
    if storage is None:
        storage = BlobStorage(
            Path(settings.BLOSSOM_DATA_DIR), settings.BLOSSOM_MAX_BLOB_SIZE
        )

    app = web.Application(
        middlewares=[cors_middleware, error_middleware],
        client_max_size=settings.BLOSSOM_MAX_BLOB_SIZE + 1024 * 1024,
    )
    app[STORAGE_KEY] = storage

    app.router.add_get("/", health)
    app.router.add_route("OPTIONS", "/upload", options_upload)
    app.router.add_put("/upload", upload_legacy)
    app.router.add_head("/upload", head_upload)
    app.router.add_route("*", "/upload", upload_method_not_allowed)

    app.router.add_route("OPTIONS", PUBKEY_ROUTE, options_list)
    app.router.add_get(PUBKEY_ROUTE, list_blobs)
    app.router.add_route("*", PUBKEY_ROUTE, list_method_not_allowed)

    app.router.add_route("OPTIONS", BLOB_ROUTE, options_blob)
    app.router.add_get(BLOB_ROUTE, get_blob)
    app.router.add_head(BLOB_ROUTE, head_blob)
    app.router.add_put(BLOB_ROUTE, put_blob)
    app.router.add_delete(BLOB_ROUTE, delete_blob)
    app.router.add_route("*", BLOB_ROUTE, blob_method_not_allowed)

    return app


def main() -> None:
    web.run_app(
        create_app(),
        host=settings.BLOSSOM_HOST,
        port=settings.BLOSSOM_PORT,
    )


if __name__ == "__main__":
    main()
