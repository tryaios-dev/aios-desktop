"""Download a pinned test model for the engine tests and check its SHA-256 (CI, any OS).

uv run python tools/fetch_test_model.py <url> <sha256> <destination>

A failed download is tried again (5 attempts, 5 s apart), as ci.yml's curl downloads are: a
short outage of the model host should not fail a CI run.
"""

import hashlib
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ATTEMPTS = 5
RETRY_DELAY_S = 5


def main() -> int:
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    url, expected, dest = sys.argv[1], sys.argv[2].lower(), Path(sys.argv[3])
    if not url.startswith("https://"):
        raise SystemExit("only https URLs")
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".part")
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(url, timeout=300) as resp, partial.open("wb") as out:  # noqa: S310
                shutil.copyfileobj(resp, out)
            break
        except (urllib.error.URLError, OSError) as exc:
            if attempt == ATTEMPTS:
                raise SystemExit(
                    f"test model download failed after {ATTEMPTS} attempts: {exc}"
                ) from None
            print(f"download attempt {attempt} failed ({exc}); trying again in {RETRY_DELAY_S} s")
            time.sleep(RETRY_DELAY_S)
    h = hashlib.sha256()
    with partial.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != expected:
        partial.unlink()
        raise SystemExit(f"test model digest mismatch: {h.hexdigest()}")
    partial.replace(dest)
    print(f"{dest.name}: {dest.stat().st_size} bytes, SHA-256 ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
