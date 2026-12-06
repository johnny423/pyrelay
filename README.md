# What is PyRelay?

PyRelay is a python implementation of a NOSTR Relay, using asyncio.
Don't know whats NOSTR is? check it out [here](https://nostr.com/).

# Quick start

### Installing

PyRelay require python 3.11.
I suggest setting up virtual env before running locally.

Install using git

```bash
git clone https://github.com/johnny423/pyrelay
cd pyrelay
```

### Run with docker compose

PyRelay runs as 3 independent services via docker-compose:

| Service | Port | Description |
|---------|------|-------------|
| `relay` | 8001 | Nostr relay (websocket) |
| `blossom` | 8002 | Blossom media server (NIP-B7/BUDs) |
| `nip96` | 8003 | NIP-96 HTTP File Storage (deprecated) |

```bash
# Start all 3 services
docker compose up -d

# Start individual service
docker compose up -d relay
# or
docker compose up -d blossom
# or
docker compose up -d nip96
```

**Environment variables** (in `.env`):

```bash
# Relay
DOMAIN=localhost

# Blossom
BLOSSOM_HOST=0.0.0.0
BLOSSOM_PORT=8002
BLOSSOM_DATA_DIR=blossom_data
BLOSSOM_MAX_BLOB_SIZE=104857600

# NIP-96
NIP96_HOST=0.0.0.0
NIP96_PORT=8003
NIP96_PUBLIC_URL=
```

**Health checks**:
- Relay: `curl -H 'Accept: application/nostr+json' http://localhost:8001` (NIP-11 doc)
- Blossom: `curl http://localhost:8002/` (returns `ok`)
- NIP-96: `curl http://localhost:8003/.well-known/nostr/nip96.json` (server metadata)

### Install Locally

Install dependencies, without dev dependencies

```bash
pip install -r requirements.txt
```

If you have trouble with installing `secp256k1` try executing

On fedora `python-devel` should be installed

```bash
# dnf install python-devel
```

```bash
pip install wheel
```
then
```bash
python setup.py bdist_wheel 
```
and rerun  
```bash
pip install -r requirements.txt
```

### Run the server locally

```bash
python -m pyrelay.relay.server
```

Set `RELAY_URL=wss://relay.example.com` to validate the `relay` tag of
NIP-42 authentication and NIP-62 vanish requests against the public URL of this
relay. When it is unset, NIP-62 requests targeting any relay URL are honored.

The NIP-11 relay information document is available on the websocket port:

```bash
curl -H 'Accept: application/nostr+json' http://localhost:8001
```

### Run the Blossom media server

PyRelay includes a Blossom-compatible media server implementing the mandatory
BUD-01 endpoints plus upload, deletion, listing, and NIP-98/BUD-11 auth:

```bash
python -m pyrelay.blossom.server
```

Configuration:

```bash
export BLOSSOM_HOST=0.0.0.0
export BLOSSOM_PORT=8002
export BLOSSOM_DATA_DIR=blossom_data
export BLOSSOM_PUBLIC_URL=https://blossom.example.com
export BLOSSOM_MAX_BLOB_SIZE=104857600
```

`BLOSSOM_PUBLIC_URL` should be the absolute public base URL of the media
server. It is used in blob descriptors and to validate NIP-98 authorization
events; when unset it is derived from each request's `Host` header.

Uploads, deletes, and listings require a `Nostr` `Authorization` header. Both
NIP-98 kind `27235` events and BUD-11 kind `24242` tokens are accepted:

- NIP-98: `u` must match the exact request URL, `method` must match, and an
  optional `payload` tag must match the uploaded body.
- BUD-11: `t` must match the endpoint action (`upload`, `delete`, `list`), the
  token must not be expired, `x` must match the blob for upload/delete, and
  optional `server` tags must match this server's hostname.

Implemented routes:

- `GET|HEAD /<sha256>[.ext]` with `Range` support
- `PUT /<sha256>` and legacy `PUT /upload`
- `HEAD /upload` upload preflight
- `DELETE /<sha256>`
- `GET /list/<pubkey>`
- `OPTIONS` feature discovery and CORS on all responses

The relay also stores NIP-94 kind `1063` file metadata events and BUD-03 kind
`10063` Blossom server lists.

### Run the NIP-96 HTTP File Storage server

PyRelay also includes a NIP-96 (deprecated) HTTP file storage server for
compatibility. It shares the same blob storage as Blossom and authenticates
uploads, deletes, and listings with NIP-98:

```bash
python -m pyrelay.nip96.server
```

Configuration:

```bash
export NIP96_HOST=0.0.0.0
export NIP96_PORT=8003
export NIP96_PUBLIC_URL=https://files.example.com
```

Implemented routes:

- `GET|HEAD /.well-known/nostr/nip96.json` server metadata
- `POST /` multipart/form-data upload (NIP-98 auth required)
- `GET|HEAD /<sha256>[.ext]` download
- `DELETE /<sha256>[.ext]` delete (NIP-98 auth required)
- `GET /?page=x&count=y` list authenticated user's files (NIP-98 auth required)

# Developer Setup

Download and install the latest version of git.

Configure git with your username and email.

```bash
git config --global user.name 'your name'
git config --global user.email 'your email'
```

Make sure you have a GitHub account.

Clone the repository locally.

```bash
git clone https://github.com/johnny423/pyrelay
cd pyrelay
```

Install dependencies, include dev dependencies

```bash
pip install -r requirements.txt -r requirements-dev.txt -r requirements-test.txt
```

Install pre-commit

```bash
pre-commit install
```

Then, before committing, make sure `Run git hooks` is checked.

### Running tests

You can run the tests with the scripts

```bash
./scripts/test.sh
```

# Support status

[Check the NIPs in here](https://github.com/nostr-protocol/nips)

## Supported NIPs

| supported | NIP    | description                                                  |
|-----------|--------|--------------------------------------------------------------|
| V         | NIP-01 | Basic protocol flow description                              |
| V         | NIP-02 | Contact List and Petnames                                    |
| V         | NIP-03 | OpenTimestamps Attestations for Events                       |
| V         | NIP-04 | Encrypted Direct Message                                     |
| V         | NIP-05 | Mapping Nostr keys to DNS-based internet identifiers         |
| V         | NIP-06 | Basic key derivation from mnemonic seed phrase               |
| V         | NIP-07 | window.nostr capability for web browsers                     |
| X         | NIP-08 | Handling Mentions                                            |
| V         | NIP-09 | Event Deletion                                               |
| X         | NIP-10 | Conventions for clients' use of e and p tags in text events. |
| V         | NIP-11 | Relay Information Document                                   |
| V         | NIP-12 | Generic Tag Queries                                          |
| X         | NIP-13 | Proof of Work                                                |
| X         | NIP-14 | Subject tag in text events.                                  |
| V         | NIP-15 | End of Stored Events Notice                                  |
| X         | NIP-16 | Event Treatment                                              |
| V         | NIP-17 | Private Direct Messages (gift wrap access control)           |
| V         | NIP-18 | Reposts                                                      |
| V         | NIP-19 | bech32-encoded entities                                      |
| V         | NIP-20 | Command Results                                              |
| X         | NIP-22 | Event created_at Limits                                      |
| X         | NIP-25 | Reactions                                                    |
| X         | NIP-26 | Delegated Event Signing                                      |
| X         | NIP-28 | Public Chat                                                  |
| V         | NIP-33 | Parameterized Replaceable Events (addressable, NIP-01)       |
| X         | NIP-36 | Sensitive Content                                            |
| V         | NIP-40 | Expiration Timestamp                                         |
| V         | NIP-42 | Authentication of clients to relays                          |
| V         | NIP-59 | Gift Wrap                                                    |
| V         | NIP-62 | Request to Vanish                                            |
| V         | NIP-94 | File Metadata                                                |
| V         | NIP-96 | HTTP File Storage Integration (deprecated, use NIP-B7)      |
| V         | NIP-98 | HTTP Auth                                                    |
| V         | NIP-B7 | Blossom media                                                |
