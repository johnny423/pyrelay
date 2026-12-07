from os import environ
from pathlib import Path
from typing import Optional

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
except ImportError:
    pass

from pydantic import AnyUrl, BaseModel


class RelaySettings(BaseModel):
    ASYNC_SQLALCHEMY_DATABASE_URI: AnyUrl = "sqlite+aiosqlite:///data.db"  # type: ignore
    SQLALCHEMY_DATABASE_URI: AnyUrl = "sqlite:///data.db"  # type: ignore

    # Public relay URL, used to validate the NIP-42 and NIP-62 "relay" tags.
    # When unset, only the presence of the tag is checked.
    RELAY_URL: Optional[str] = None

    # NIP-11 relay information document
    RELAY_NAME: str = "PyRelay"
    RELAY_DESCRIPTION: str = "A Python asyncio Nostr relay."
    RELAY_CONTACT: Optional[str] = None
    RELAY_PUBKEY: Optional[str] = None
    RELAY_ICON: Optional[str] = None
    RELAY_BANNER: Optional[str] = None
    RELAY_TERMS_OF_SERVICE: Optional[str] = None

    # Blossom media server (NIP-B7 / BUDs)
    BLOSSOM_HOST: str = "0.0.0.0"
    BLOSSOM_PORT: int = 8002
    BLOSSOM_DATA_DIR: str = "blossom_data"
    # Absolute public base URL used in blob descriptors and auth validation,
    # for example https://blossom.example.com. When unset, it is derived from
    # each request's Host header.
    BLOSSOM_PUBLIC_URL: Optional[str] = None
    BLOSSOM_MAX_BLOB_SIZE: int = 100 * 1024 * 1024

    # NIP-96 HTTP File Storage (deprecated, use NIP-B7/Blossom)
    NIP96_HOST: str = "0.0.0.0"
    NIP96_PORT: int = 8003
    NIP96_PUBLIC_URL: Optional[str] = None


settings = RelaySettings.parse_obj(environ)
