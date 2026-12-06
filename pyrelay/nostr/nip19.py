"""NIP-19: bech32-encoded entities.

Implements bech32 encoding/decoding for nostr entities:
npub, nsec, note, nprofile, nevent, naddr, nrelay.

These formats are for human-friendly display and input only; the core
protocol still uses hex-encoded public keys, event ids and event data.
"""

from dataclasses import dataclass, field
from typing import Optional

_BECH32_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_BECH32_CHARSET_REV = {ch: i for i, ch in enumerate(_BECH32_CHARSET)}


def _bech32_polymod(values: list[int]) -> int:
    """Bech32 polymod checksum function."""
    generator = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    chk = 1
    for value in values:
        top = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ value
        for i in range(5):
            chk ^= generator[i] if ((top >> i) & 1) else 0
    return chk


def _bech32_hrp_expand(hrp: str) -> list[int]:
    return [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]


def _bech32_verify_checksum(hrp: str, data: list[int]) -> bool:
    return _bech32_polymod(_bech32_hrp_expand(hrp) + data) == 1


def _bech32_create_checksum(hrp: str, data: list[int]) -> list[int]:
    values = _bech32_hrp_expand(hrp) + data + [0, 0, 0, 0, 0, 0]
    polymod = _bech32_polymod(values) ^ 1
    return [(polymod >> 5 * (5 - i)) & 31 for i in range(6)]


def _bech32_encode(hrp: str, data: list[int]) -> str:
    combined = data + _bech32_create_checksum(hrp, data)
    return hrp + "1" + "".join(_BECH32_CHARSET[d] for d in combined)


def _bech32_decode(bech: str) -> Optional[tuple[str, list[int]]]:
    if len(bech) < 8 or len(bech) > 5000:
        return None

    if any(ord(c) < 33 or ord(c) > 126 for c in bech):
        return None

    bech_lower = bech.lower()
    if bech != bech_lower and bech != bech.upper():
        return None

    bech = bech_lower

    pos = bech.rfind("1")
    if pos == -1 or pos < 1 or pos > len(bech) - 7:
        return None

    hrp = bech[:pos]
    data_chars = bech[pos + 1 :]

    data = []
    for c in data_chars:
        if c not in _BECH32_CHARSET_REV:
            return None
        data.append(_BECH32_CHARSET_REV[c])

    if not _bech32_verify_checksum(hrp, data):
        return None

    return hrp, data[:-6]


def _convert_bits(
    data: bytes, frombits: int, tobits: int, pad: bool = True
) -> list[int]:
    acc = 0
    bits = 0
    result = []
    maxv = (1 << tobits) - 1
    max_acc = (1 << (frombits + tobits - 1)) - 1
    for value in data:
        acc = ((acc << frombits) | value) & max_acc
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            result.append((acc >> bits) & maxv)
    if pad:
        if bits:
            result.append((acc << (tobits - bits)) & maxv)
    elif bits >= frombits or ((acc << (tobits - bits)) & maxv):
        raise ValueError("invalid bit conversion")
    return result


def _decode_bytes(data: list[int]) -> bytes:
    """Convert 5-bit groups back to bytes, ignoring incomplete trailing group."""
    acc = 0
    bits = 0
    out = bytearray()
    for value in data:
        acc = (acc << 5) | value
        bits += 5
        if bits >= 8:
            bits -= 8
            out.append((acc >> bits) & 0xFF)
    return bytes(out)


# Public key / id prefixes (bare keys and ids)
BARE_PREFIXES = {"npub", "nsec", "note"}
# TLV prefixes
TLV_PREFIXES = {"nprofile", "nevent", "naddr", "nrelay"}


@dataclass
class NIP19Entity:
    prefix: str
    data: bytes


def encode_npub(pubkey_hex: str) -> str:
    data = _convert_bits(bytes.fromhex(pubkey_hex), 8, 5)
    return _bech32_encode("npub", data)


def decode_npub(npub: str) -> str:
    hrp, data = _decode(bech=npub, allowed={"npub"})
    return _decode_bytes(data).hex()


def encode_nsec(private_key_hex: str) -> str:
    data = _convert_bits(bytes.fromhex(private_key_hex), 8, 5)
    return _bech32_encode("nsec", data)


def decode_nsec(nsec: str) -> str:
    hrp, data = _decode(bech=nsec, allowed={"nsec"})
    return _decode_bytes(data).hex()


def encode_note(event_id_hex: str) -> str:
    data = _convert_bits(bytes.fromhex(event_id_hex), 8, 5)
    return _bech32_encode("note", data)


def decode_note(note: str) -> str:
    hrp, data = _decode(bech=note, allowed={"note"})
    return _decode_bytes(data).hex()


@dataclass
class NProfile:
    pubkey: str
    relays: list[str] = field(default_factory=list)


def encode_nprofile(pubkey_hex: str, relays: Optional[list[str]] = None) -> str:
    tlv = bytearray()
    tlv.append(0)
    tlv.append(32)
    tlv.extend(bytes.fromhex(pubkey_hex))

    relays = relays or []
    for relay in relays:
        relay_bytes = relay.encode("ascii")
        tlv.append(1)
        tlv.append(len(relay_bytes))
        tlv.extend(relay_bytes)

    data = _convert_bits(bytes(tlv), 8, 5)
    return _bech32_encode("nprofile", data)


def decode_nprofile(nprofile: str) -> NProfile:
    hrp, data = _decode(bech=nprofile, allowed={"nprofile"})
    return _parse_tlv(_decode_bytes(data), "nprofile")


@dataclass
class NEvent:
    event_id: str
    relays: list[str] = field(default_factory=list)
    author: Optional[str] = None
    kind: Optional[int] = None


def encode_nevent(
    event_id_hex: str,
    relays: Optional[list[str]] = None,
    author_hex: Optional[str] = None,
    kind: Optional[int] = None,
) -> str:
    tlv = bytearray()
    tlv.append(0)
    tlv.append(32)
    tlv.extend(bytes.fromhex(event_id_hex))

    relays = relays or []
    for relay in relays:
        relay_bytes = relay.encode("ascii")
        tlv.append(1)
        tlv.append(len(relay_bytes))
        tlv.extend(relay_bytes)

    if author_hex is not None:
        tlv.append(2)
        tlv.append(32)
        tlv.extend(bytes.fromhex(author_hex))

    if kind is not None:
        tlv.append(3)
        tlv.append(4)
        tlv.extend(kind.to_bytes(4, "big"))

    data = _convert_bits(bytes(tlv), 8, 5)
    return _bech32_encode("nevent", data)


def decode_nevent(nevent: str) -> NEvent:
    hrp, data = _decode(bech=nevent, allowed={"nevent"})
    return _parse_tlv(_decode_bytes(data), "nevent")


@dataclass
class NAddr:
    identifier: str  # d tag value (empty string for normal replaceable)
    relays: list[str] = field(default_factory=list)
    author: Optional[str] = None
    kind: Optional[int] = None


def encode_naddr(
    identifier: str,
    author_hex: str,
    kind: int,
    relays: Optional[list[str]] = None,
) -> str:
    tlv = bytearray()
    identifier_bytes = identifier.encode("utf-8")
    tlv.append(0)
    tlv.append(len(identifier_bytes))
    tlv.extend(identifier_bytes)

    relays = relays or []
    for relay in relays:
        relay_bytes = relay.encode("ascii")
        tlv.append(1)
        tlv.append(len(relay_bytes))
        tlv.extend(relay_bytes)

    tlv.append(2)
    tlv.append(32)
    tlv.extend(bytes.fromhex(author_hex))

    tlv.append(3)
    tlv.append(4)
    tlv.extend(kind.to_bytes(4, "big"))

    data = _convert_bits(bytes(tlv), 8, 5)
    return _bech32_encode("naddr", data)


def decode_naddr(naddr: str) -> NAddr:
    hrp, data = _decode(bech=naddr, allowed={"naddr"})
    return _parse_tlv(_decode_bytes(data), "naddr")


@dataclass
class NRelay:
    relay: str


def encode_nrelay(relay: str) -> str:
    data = _convert_bits(relay.encode("utf-8"), 8, 5)
    return _bech32_encode("nrelay", data)


def decode_nrelay(nrelay: str) -> NRelay:
    hrp, data = _decode(bech=nrelay, allowed={"nrelay"})
    return NRelay(relay=_decode_bytes(data).decode("utf-8"))


def _decode(bech: str, allowed: set[str]) -> tuple[str, list[int]]:
    result = _bech32_decode(bech)
    if result is None:
        raise ValueError(f"invalid bech32 string: {bech}")
    hrp, data = result
    if hrp not in allowed:
        raise ValueError(f"unexpected bech32 prefix '{hrp}', expected one of {allowed}")
    return hrp, data


def _parse_tlv(raw: bytes, prefix: str):
    if prefix == "nprofile":
        return _parse_nprofile_tlv(raw)
    if prefix == "nevent":
        return _parse_nevent_tlv(raw)
    if prefix == "naddr":
        return _parse_naddr_tlv(raw)
    if prefix == "nrelay":
        return _parse_nrelay_tlv(raw)
    raise ValueError(f"unsupported TLV prefix: {prefix}")


def _read_tlv(raw: bytes) -> dict[int, list[bytes]]:
    tlv: dict[int, list[bytes]] = {}
    i = 0
    while i < len(raw):
        if i + 2 > len(raw):
            break
        t = raw[i]
        l = raw[i + 1]
        i += 2
        if i + l > len(raw):
            break
        tlv.setdefault(t, []).append(raw[i : i + l])
        i += l
    return tlv


def _parse_nprofile_tlv(raw: bytes) -> NProfile:
    tlv = _read_tlv(raw)
    pubkey_entries = tlv.get(0, [])
    if not pubkey_entries:
        raise ValueError("nprofile missing pubkey TLV")
    pubkey = pubkey_entries[-1].hex()

    relays = []
    for entry in tlv.get(1, []):
        try:
            relays.append(entry.decode("ascii"))
        except UnicodeDecodeError:
            continue

    return NProfile(pubkey=pubkey, relays=relays)


def _parse_nevent_tlv(raw: bytes) -> NEvent:
    tlv = _read_tlv(raw)
    event_id_entries = tlv.get(0, [])
    if not event_id_entries:
        raise ValueError("nevent missing event id TLV")
    event_id = event_id_entries[-1].hex()

    relays = []
    for entry in tlv.get(1, []):
        try:
            relays.append(entry.decode("ascii"))
        except UnicodeDecodeError:
            continue

    author = None
    author_entries = tlv.get(2, [])
    if author_entries:
        author = author_entries[-1].hex()

    kind = None
    kind_entries = tlv.get(3, [])
    if kind_entries:
        kind = int.from_bytes(kind_entries[-1], "big")

    return NEvent(
        event_id=event_id,
        relays=relays,
        author=author,
        kind=kind,
    )


def _parse_naddr_tlv(raw: bytes) -> NAddr:
    tlv = _read_tlv(raw)
    identifier_entries = tlv.get(0, [])
    if not identifier_entries:
        raise ValueError("naddr missing identifier TLV")
    identifier = identifier_entries[-1].decode("utf-8")

    relays = []
    for entry in tlv.get(1, []):
        try:
            relays.append(entry.decode("ascii"))
        except UnicodeDecodeError:
            continue

    author = None
    author_entries = tlv.get(2, [])
    if author_entries:
        author = author_entries[-1].hex()

    kind = None
    kind_entries = tlv.get(3, [])
    if kind_entries:
        kind = int.from_bytes(kind_entries[-1], "big")

    return NAddr(identifier=identifier, relays=relays, author=author, kind=kind)


def _parse_nrelay_tlv(raw: bytes) -> NRelay:
    return NRelay(relay=raw.decode("utf-8"))
