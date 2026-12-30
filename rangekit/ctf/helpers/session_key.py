#!/usr/bin/env python3
"""Offline wordlist check for the key behind a Flask or Starlette/FastAPI `session` cookie.

Both frameworks sign with itsdangerous and both cookies look like `<payload>.<time>.<signature>`,
but they derive the key differently. A Flask-only tool reports "no hit" on a Starlette cookie even
when the key is in the list, so every candidate is tried in both formats.

    python3 -I session_key.py '<cookie>' --word myapp --word secret -w rockyou.txt
    python3 -I session_key.py --self-test

--word values are also tried in pairs (`myapp-secret`, `secret_myapp`, ...). Feed it names and strings
taken from the challenge first. Standard library only; it sends nothing. Exit code 1 means no hit.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import itertools
import json
import sys
import zlib

COMMON = ("secret", "dev", "test", "changeme", "change-me", "supersecret", "super-secret-key", "secret-key",
          "secret_key", "SECRET_KEY", "your-secret-key", "dev-secret", "session", "key")
SHA1_SIZE = 20  # itsdangerous' default signature; the cookie format fixes the algorithm
# made with itsdangerous itself; both carry {"user": "guest"} and the key below
VECTOR_KEY = b"correct horse"
VECTORS = {
    "starlette": "eyJ1c2VyIjogImd1ZXN0In0=.ay2L-A.IJY-u_VzzbnhI6lMCPsCiuompn4",
    "flask": "eyJ1c2VyIjoiZ3Vlc3QifQ.ay2L-A.VNMpr7kyBjXcf6yPv8VnuREBH3Y",
}


def unpad_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def split_cookie(cookie: str) -> tuple[bytes, bytes]:
    """Return (signed part, signature)."""
    signed, dot, signature = cookie.strip().strip('"').rpartition(".")
    raw = unpad_decode(signature) if dot else b""
    if len(raw) != SHA1_SIZE or "." not in signed:
        raise ValueError("not an itsdangerous SHA-1 cookie: expected <payload>.<time>.<signature>")
    return signed.encode(), raw


def show_payload(cookie: str) -> str:
    body = cookie.strip().strip('"').rsplit(".", 2)[0]
    try:
        raw = zlib.decompress(unpad_decode(body[1:])) if body.startswith(".") else unpad_decode(body)
        return json.dumps(json.loads(raw), ensure_ascii=False)
    except (ValueError, zlib.error):
        return "(not JSON)"


def matching_format(key: bytes, signed: bytes, signature: bytes) -> str | None:
    # not our choice of hash: this reproduces how Starlette derives its signing key
    starlette = hashlib.sha1(b"itsdangerous.Signer" + b"signer" + key).digest()  # NOSONAR  # skipcq: BAN-B324
    if hmac.compare_digest(hmac.digest(starlette, signed, "sha1"), signature):
        return "starlette"
    flask = hmac.digest(key, b"cookie-session", "sha1")
    if hmac.compare_digest(hmac.digest(flask, signed, "sha1"), signature):
        return "flask"
    return None


def candidates(words: list[str], wordlist: str | None):
    singles = list(dict.fromkeys([*words, *COMMON]))
    yield from (word.encode() for word in singles)
    for first, second in itertools.product(singles, repeat=2):
        for joint in ("", "-", "_", ":"):
            yield f"{first}{joint}{second}".encode()
    if wordlist:
        # the user's own wordlist, named on the command line
        with open(wordlist, "rb") as stream:  # NOSONAR  # skipcq: PTC-W6004
            for line in stream:
                yield line.rstrip(b"\r\n")


def crack(cookie: str, keys) -> tuple[bytes | None, str | None, int]:
    signed, signature = split_cookie(cookie)
    tried = 0
    for tried, key in enumerate(keys, 1):
        found = matching_format(key, signed, signature)
        if found:
            return key, found, tried
    return None, None, tried


def self_test() -> bool:
    for name, cookie in VECTORS.items():
        if crack(cookie, [b"wrong", VECTOR_KEY])[:2] != (VECTOR_KEY, name):
            return False
        if crack(cookie, [b"wrong"])[0] is not None:
            return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cookie", nargs="?")
    parser.add_argument("-w", "--wordlist")
    parser.add_argument("--word", action="append", default=[], help="string from the challenge (repeatable)")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if not self_test():  # a "no hit" only means something when the formulas are right
        print("self-test FAILED")
        return 3
    if args.self_test:
        print("self-test OK")
        return 0
    if not args.cookie:
        parser.error("give a cookie, or --self-test")
    try:
        print("payload:", show_payload(args.cookie))
        key, found, tried = crack(args.cookie, candidates(args.word, args.wordlist))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if key is None:
        print(f"no hit in {tried} keys (starlette and flask formats)")
        return 1
    print(f"KEY {key!r} ({found} format, {tried} tried)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
