"""The password-protected page (plan/16-html-export.md, stage 2).

The file is a small shell page, a password form with a generic title, and the encrypted page as a base64
payload. The browser derives the key with Web Crypto (PBKDF2-SHA256), decrypts with AES-256-GCM (a wrong
password fails the tag: no password hash is kept or compared) and the decrypted page replaces the shell.

The payload is a binary container, not the page with its images inside base64:
    4 bytes (big endian): the length of the header | the header (UTF-8 JSON: {"html": the page, "images":
    [the length of each image]}) | the images, one after another
The page's images are `data-src="@n"` placeholders, the shell turns each image into a `Blob` URL.

Nothing home-made: PBKDF2 from the standard library, AES-GCM from `cryptography`, a fresh random salt and
IV per file. The typed password is normalised (spaces removed, upper case) in `normalise_password` and in
`shell.js`: change both together.
"""

import base64
import hashlib
import hmac
import json
import os
import struct
from pathlib import Path

from .html import StudentPage, render_plain

ITERATIONS = 1_000_000          # PBKDF2-SHA256 (OWASP: 600,000; more, to make up for the short password)
SALT_BYTES, IV_BYTES, KEY_BYTES = 16, 12, 32
AAD = b"omr-html-1"             # authenticated with the data: a file with another format version doesn't open
VERSION = 1


def normalise_password(typed: str) -> str:
    """What is derived from what the student typed: no spaces, upper case (`shell.js` does the same)."""
    return "".join(typed.split()).upper()


# 35 characters: the capitals without the look-alikes I, O and Q, the digits 2 to 9, four symbols (~30.8 bits in 6).
# Changed 2026-11-13 (was 39, with `& + = ?` too: hard to tell apart when read aloud or copied): the passwords of an
# exam exported before are no longer derived the same; the ones given out stay valid for the pages already on a host.
ALPHABET = "ABCDEFGHJKLMNPRSTUVWXYZ" + "23456789" + "#$%@"
PASSWORD_LENGTH = 6


def derive_password(key: bytes, copy: int) -> str:
    """The password of a copy: HMAC-SHA256 of the copy number under the store's secret `key`, the first 8 bytes
    as a number taken modulo 35^6 (the bias, 2^64 against 1.8 billion, is negligible) written in base 35, six
    characters with the leading ones kept. Derived, never stored: a re-export gives the same password."""
    digest = hmac.new(key, str(copy).encode("ascii"), hashlib.sha256).digest()
    n = int.from_bytes(digest[:8], "big") % len(ALPHABET) ** PASSWORD_LENGTH
    out = []
    for _ in range(PASSWORD_LENGTH):
        n, r = divmod(n, len(ALPHABET))
        out.append(ALPHABET[r])
    return "".join(reversed(out))


def derive_key(password: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", normalise_password(password).encode("utf-8"), salt, iterations, KEY_BYTES)


def pack(html: str, images: list[bytes]) -> bytes:
    """The container: header length, header (the page and the length of each image), the images."""
    header = json.dumps({"html": html, "images": [len(i) for i in images]}, ensure_ascii=False).encode("utf-8")
    return struct.pack(">I", len(header)) + header + b"".join(images)


def unpack(data: bytes) -> tuple[str, list[bytes]]:
    (size,) = struct.unpack(">I", data[:4])
    header = json.loads(data[4:4 + size].decode("utf-8"))
    images, at = [], 4 + size
    for n in header["images"]:
        images.append(data[at:at + n])
        at += n
    return header["html"], images


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _asset(name: str) -> str:
    return Path(__file__).with_name(name).read_text(encoding="utf-8")


def protected_page(page: StudentPage, password: str, iterations: int = ITERATIONS) -> str:
    """The shell page with `page` encrypted by `password`."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    images = [img for card in page.cards for img, _, _ in card.images]
    plain = pack(render_plain(page, [f"@{n}" for n in range(len(images))]), images)
    salt, iv = os.urandom(SALT_BYTES), os.urandom(IV_BYTES)
    data = AESGCM(derive_key(password, salt, iterations)).encrypt(iv, plain, AAD)
    payload = json.dumps({"v": VERSION, "kdf": "PBKDF2-SHA256", "iter": iterations, "salt": _b64(salt),
                          "iv": _b64(iv), "data": _b64(data)})
    return (_asset("shell.html").replace("{{STYLE}}", _asset("shell.css"))
            .replace("{{SCRIPT}}", _asset("shell.js")).replace("{{PAYLOAD}}", payload))


def open_protected(shell: str, password: str) -> tuple[str, list[bytes]]:
    """Decrypts a shell page as the browser does (for the tests and the Preview): the page and its images.
    Raises ValueError for a wrong password."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    start = shell.index('<script type="application/json" id="omr-payload">') + len('<script type="application/json" id="omr-payload">')
    payload = json.loads(shell[start:shell.index("</script>", start)])
    if payload["v"] != VERSION:
        raise ValueError(f"unknown format version {payload['v']}")
    key = derive_key(password, base64.b64decode(payload["salt"]), payload["iter"])
    try:
        plain = AESGCM(key).decrypt(base64.b64decode(payload["iv"]), base64.b64decode(payload["data"]), AAD)
    except InvalidTag:
        raise ValueError("wrong password") from None
    return unpack(plain)
