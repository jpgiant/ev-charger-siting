"""Downloads with a local cache."""

from __future__ import annotations

import time
from pathlib import Path

import requests

TIMEOUT = 120


def session(user_agent: str) -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = user_agent
    return s


def download(s: requests.Session, url: str, dest: Path, refresh: bool = False) -> Path:
    """Stream url to dest; reuse an existing file unless refresh is set."""
    if dest.exists() and not refresh:
        print(f"cached {dest.name}")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    # write to .part first so an interrupted download is not mistaken for a complete one
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"downloading {url}")
    with s.get(url, stream=True, timeout=TIMEOUT) as r:
        r.raise_for_status()
        total = 0
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)
                total += len(chunk)
    tmp.replace(dest)
    print(f"saved {dest.name} ({total / 1e6:.1f} MB)")
    return dest


RETRY_STATUS = {429, 500, 502, 503, 504}


def get_json(
    s: requests.Session, url: str, params: dict | None = None, tries: int = 4, wait: float = 5
) -> dict:
    """GET JSON; retries timeouts and transient 5xx/429 with growing waits."""
    for i in range(tries):
        try:
            r = s.get(url, params=params, timeout=TIMEOUT)
            if r.status_code not in RETRY_STATUS:
                r.raise_for_status()
                return r.json()
            err: Exception = requests.HTTPError(f"{r.status_code} for {r.url}", response=r)
        except (requests.ConnectionError, requests.Timeout) as e:
            err = e
        if i < tries - 1:
            print(f"retry {i + 1}/{tries - 1} after {wait * 2**i:.0f}s: {err}")
            time.sleep(wait * 2**i)
    raise err
