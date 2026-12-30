"""Optional download of the pinned reference GGUF files."""

import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

from backends import BASE, GGUF


def verify(path, item):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != item["sha256"]:
            raise ValueError(f"Checksum mismatch for {item['filename']}")


def fetch():
    GGUF.mkdir(parents=True, exist_ok=True)
    for item in json.loads((BASE / "examples/models.json").read_text("utf-8")):
        path = GGUF / item["filename"]
        if path.exists():
            verify(path, item)
        else:
            print("Downloading", path.name, flush=True)
            with NamedTemporaryFile(dir=GGUF, delete=False) as f:
                temp = Path(f.name)
            try:
                with (
                    httpx.stream(
                        "GET", item["url"], timeout=90, follow_redirects=True
                    ) as stream,
                    temp.open("wb") as f,
                ):
                    stream.raise_for_status()
                    for block in stream.iter_bytes():
                        f.write(block)
                verify(temp, item)
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        print("Verified", path.name)


if __name__ == "__main__":
    fetch()
