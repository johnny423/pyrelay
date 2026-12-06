from pydantic import BaseModel


class NIPConfig(BaseModel):
    # NIP-9: Event deletion
    nip_9: bool = True

    # NIP-11: Relay Information Document
    nip_11: bool = True

    # NIP-12: Generic Tag Queries
    nip_12: bool = True

    # NIP-15: End of Stored Events Notice
    nip_15: bool = True

    # NIP-16: End of Stored Events Notice
    nip_16: bool = False

    # NIP-17: Private Direct Messages (gift wrap access control)
    nip_17: bool = True

    # NIP-20: Command Results (implemented partly)
    nip_20: bool = True

    # NIP-22: End of Stored Events Notice
    nip_22: bool = False

    # NIP-33: Addressable events (moved to NIP-01)
    nip_33: bool = True

    # NIP-40: Expiration Timestamp
    nip_40: bool = True

    # NIP-42: Authentication of clients to relays
    nip_42: bool = True

    # NIP-62: Request to Vanish
    nip_62: bool = True


nips_config = NIPConfig()
