import json
from http import HTTPStatus
from typing import Any, Optional

from websockets.datastructures import Headers
from websockets.legacy.server import HTTPResponse

from pyrelay import __version__
from pyrelay.relay.config import settings
from pyrelay.relay.nip_config import nips_config

SOFTWARE_URL = "https://github.com/johnny423/pyrelay"

CORS_HEADERS = [
    ("Access-Control-Allow-Origin", "*"),
    ("Access-Control-Allow-Headers", "*"),
    ("Access-Control-Allow-Methods", "GET, OPTIONS"),
]


def supported_nips() -> list[int]:
    nips = {1, 2, 4, 11, 94}

    optional = {
        9: nips_config.nip_9,
        12: nips_config.nip_12,
        15: nips_config.nip_15,
        17: nips_config.nip_17,
        20: nips_config.nip_20,
        33: nips_config.nip_33,
        40: nips_config.nip_40,
        42: nips_config.nip_42,
        59: nips_config.nip_17,
        62: nips_config.nip_62,
    }
    nips |= {nip for nip, enabled in optional.items() if enabled}

    return sorted(nips)


def relay_information_document() -> dict[str, Any]:
    document: dict[str, Any] = {
        "name": settings.RELAY_NAME,
        "description": settings.RELAY_DESCRIPTION,
        "supported_nips": supported_nips(),
        "software": SOFTWARE_URL,
        "version": __version__,
        "limitation": {
            # AUTH is only required for gift wrap subscriptions, not globally.
            "auth_required": False,
            "payment_required": False,
            "restricted_writes": False,
        },
    }

    optional = {
        "contact": settings.RELAY_CONTACT,
        "pubkey": settings.RELAY_PUBKEY,
        "icon": settings.RELAY_ICON,
        "banner": settings.RELAY_BANNER,
        "terms_of_service": settings.RELAY_TERMS_OF_SERVICE,
    }
    document.update({key: value for key, value in optional.items() if value})

    return document


async def process_request(
    path: str, request_headers: Headers
) -> Optional[HTTPResponse]:
    """
    NIP-11: serve the relay information document on the websocket URI while
    leaving regular websocket upgrades untouched.
    """
    if request_headers.get("Upgrade", "").lower() == "websocket":
        return None

    accept = request_headers.get("Accept", "")
    if "application/nostr+json" in accept:
        body = json.dumps(relay_information_document()).encode("utf-8")
        headers = [
            ("Content-Type", "application/nostr+json"),
            ("Content-Length", str(len(body))),
        ] + CORS_HEADERS
        return HTTPStatus.OK, headers, body

    body = b"PyRelay\n"
    headers = [
        ("Content-Type", "text/plain; charset=utf-8"),
        ("Content-Length", str(len(body))),
    ] + CORS_HEADERS
    return HTTPStatus.OK, headers, body
