from os import environ
from typing import Optional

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


settings = RelaySettings.parse_obj(environ)
