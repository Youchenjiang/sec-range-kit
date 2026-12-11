#!/usr/bin/env python3
"""requests skeleton for web challenges: one session, optional proxy, quick helpers.

    python3 web_session.py http://target:8080
    BURP=1 python3 web_session.py http://target:8080      # route through Burp on 127.0.0.1:8080
    BURP=1 BURP_PROXY=HOST:8080 python3 web_session.py ... # Burp elsewhere, e.g. the Windows host from WSL2 NAT
    INSECURE=1 python3 web_session.py https://target       # accept a self-signed certificate

Fill in solve(); everything else is plumbing that is easy to get wrong under time pressure.
"""
from __future__ import annotations

import os
import re
import sys

import requests
import urllib3

FLAG = re.compile(rb"\w{2,16}\{[^}\s]{1,200}\}")   # EDIT: tighten to the event's flag format


class TimeoutSession(requests.Session):
    """A session whose requests give up after 15 seconds unless told otherwise."""

    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", 15)
        return super().request(*args, **kwargs)


def new_session() -> requests.Session:
    s = TimeoutSession()
    s.headers["User-Agent"] = "Mozilla/5.0 (ctf)"
    # Certificates are checked unless INSECURE is set; Burp re-signs traffic with its own CA, so BURP implies it.
    s.verify = not (os.environ.get("INSECURE") or os.environ.get("BURP"))
    if not s.verify:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    if os.environ.get("BURP"):
        s.proxies = {k: "http://" + os.environ.get("BURP_PROXY", "127.0.0.1:8080") for k in ("http", "https")}
    return s


def find_flags(body: bytes) -> list[str]:
    return sorted({m.decode(errors="replace") for m in FLAG.findall(body)})


SECRET_PARAM = re.compile(r"((?:token|key|pass\w*|secret|auth\w*|session\w*|sid)=)[^&#]*", re.I)


def show(r: requests.Response) -> requests.Response:
    url = SECRET_PARAM.sub(r"\1***", r.url)   # keep tokens out of logs and recordings
    print(f"{r.request.method} {url} -> {r.status_code} ({len(r.content)} bytes)")
    for flag in find_flags(r.content):
        print("  FLAG?", flag)
    return r


def solve(base: str, s: requests.Session) -> None:
    show(s.get(base + "/"))
    # EDIT: e.g. log in, then probe:
    # show(s.post(base + "/login", data={"username": "admin", "password": "' OR 1=1-- -"}))
    # show(s.get(base + "/api/user", params={"id": "1 UNION SELECT 1,2,3-- -"}))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    solve(sys.argv[1].rstrip("/"), new_session())
