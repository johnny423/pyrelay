from os import environ
from typing import Optional

from pydantic import AnyUrl, BaseModel


class RelaySettings(BaseModel):
    ASYNC_SQLALCHEMY_DATABASE_URI: AnyUrl = "sqlite+aiosqlite:///data.db"  # type: ignore
    SQLALCHEMY_DATABASE_URI: AnyUrl = "sqlite:///data.db"  # type: ignore

    # Public relay URL, used to validate the NIP-42 "relay" tag.
    # When unset, only the presence of the tag is checked.
    RELAY_URL: Optional[str] = None


settings = RelaySettings.parse_obj(environ)
