import json

import pytest
from websockets.datastructures import Headers

from pyrelay.relay.nip11 import (
    process_request,
    relay_information_document,
    supported_nips,
)


def test_relay_information_document():
    document = relay_information_document()

    assert document["name"]
    assert document["software"] == "https://github.com/johnny423/pyrelay"
    assert document["version"]
    assert 11 in document["supported_nips"]
    assert 17 in document["supported_nips"]
    assert 33 in document["supported_nips"]
    assert 42 in document["supported_nips"]
    assert 59 in document["supported_nips"]
    assert 62 in document["supported_nips"]
    assert document["limitation"]["auth_required"] is False


def test_supported_nips_is_sorted_and_unique():
    nips = supported_nips()
    assert nips == sorted(set(nips))


@pytest.mark.asyncio
async def test_process_request_returns_json():
    headers = Headers([("Accept", "application/nostr+json")])

    status, response_headers, body = await process_request("/", headers)

    assert status == 200
    assert ("Content-Type", "application/nostr+json") in response_headers
    assert ("Access-Control-Allow-Origin", "*") in response_headers
    assert json.loads(body)["supported_nips"] == supported_nips()


@pytest.mark.asyncio
async def test_process_request_leaves_websocket_upgrade_alone():
    headers = Headers(
        [
            ("Upgrade", "websocket"),
            ("Connection", "Upgrade"),
            ("Accept", "application/nostr+json"),
        ]
    )

    assert await process_request("/", headers) is None


@pytest.mark.asyncio
async def test_process_request_plain_http():
    status, response_headers, body = await process_request("/", Headers())

    assert status == 200
    assert ("Content-Type", "text/plain; charset=utf-8") in response_headers
    assert body == b"PyRelay\n"
