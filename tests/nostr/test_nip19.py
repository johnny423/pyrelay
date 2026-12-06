import pytest

from pyrelay.nostr.nip19 import (
    NAddr,
    NEvent,
    NProfile,
    NRelay,
    decode_naddr,
    decode_nevent,
    decode_note,
    decode_nprofile,
    decode_npub,
    decode_nrelay,
    decode_nsec,
    encode_naddr,
    encode_nevent,
    encode_note,
    encode_nprofile,
    encode_npub,
    encode_nrelay,
    encode_nsec,
)


def test_encode_decode_npub():
    pubkey_hex = "3bf0c63fcb93463407af97a5e5ee64fa883d107ef9e558472c4eb9aaaefa459d"
    expected = "npub180cvv07tjdrrgpa0j7j7tmnyl2yr6yr7l8j4s3evf6u64th6gkwsyjh6w6"

    encoded = encode_npub(pubkey_hex)
    assert encoded == expected

    decoded = decode_npub(encoded)
    assert decoded == pubkey_hex


def test_encode_decode_nsec():
    private_key_hex = "67dea2ed018072d675f5415ecfaed7d2597555e202d85b3d65ea4e58d2d92ffa"
    expected = "nsec1vl029mgpspedva04g90vltkh6fvh240zqtv9k0t9af8935ke9laqsnlfe5"

    encoded = encode_nsec(private_key_hex)
    assert encoded == expected

    decoded = decode_nsec(encoded)
    assert decoded == private_key_hex


def test_encode_decode_note():
    event_id_hex = "7e7e9c42a91bfef19fa929e5fda1b72e0ebc1a4c1141673e2794234d86addf4e"

    encoded = encode_note(event_id_hex)
    assert encoded.startswith("note1")

    decoded = decode_note(encoded)
    assert decoded == event_id_hex


def test_encode_decode_nprofile():
    nprofile_str = "nprofile1qqsrhuxx8l9ex335q7he0f09aej04zpazpl0ne2cgukyawd24mayt8gpp4mhxue69uhhytnc9e3k7mgpz4mhxue69uhkg6nzv9ejuumpv34kytnrdaksjlyr9p"
    decoded = decode_nprofile(nprofile_str)

    assert isinstance(decoded, NProfile)
    assert (
        decoded.pubkey
        == "3bf0c63fcb93463407af97a5e5ee64fa883d107ef9e558472c4eb9aaaefa459d"
    )
    assert decoded.relays == ["wss://r.x.com", "wss://djbas.sadkb.com"]

    re_encoded = encode_nprofile(decoded.pubkey, decoded.relays)
    assert re_encoded == nprofile_str


def test_encode_decode_nevent():
    event_id = "7e7e9c42a91bfef19fa929e5fda1b72e0ebc1a4c1141673e2794234d86addf4e"
    author = "3bf0c63fcb93463407af97a5e5ee64fa883d107ef9e558472c4eb9aaaefa459d"
    relays = ["wss://relay.example.com"]
    kind = 1

    encoded = encode_nevent(event_id, relays=relays, author_hex=author, kind=kind)
    decoded = decode_nevent(encoded)

    assert isinstance(decoded, NEvent)
    assert decoded.event_id == event_id
    assert decoded.relays == relays
    assert decoded.author == author
    assert decoded.kind == kind


def test_encode_decode_naddr():
    identifier = "my-d-tag"
    author = "3bf0c63fcb93463407af97a5e5ee64fa883d107ef9e558472c4eb9aaaefa459d"
    kind = 30023
    relays = ["wss://relay.example.com"]

    encoded = encode_naddr(
        identifier=identifier,
        author_hex=author,
        kind=kind,
        relays=relays,
    )
    decoded = decode_naddr(encoded)

    assert isinstance(decoded, NAddr)
    assert decoded.identifier == identifier
    assert decoded.author == author
    assert decoded.kind == kind
    assert decoded.relays == relays


def test_encode_decode_nrelay():
    relay = "wss://relay.example.com"
    encoded = encode_nrelay(relay)
    decoded = decode_nrelay(encoded)

    assert isinstance(decoded, NRelay)
    assert decoded.relay == relay


def test_invalid_prefix_raises():
    from pyrelay.nostr.nip19 import _decode

    with pytest.raises(ValueError, match="unexpected bech32 prefix"):
        _decode(
            "npub180cvv07tjdrrgpa0j7j7tmnyl2yr6yr7l8j4s3evf6u64th6gkwsyjh6w6", {"nsec"}
        )
