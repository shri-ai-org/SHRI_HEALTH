"""Downloads the model weights listed in weights.json into a folder, at image build time only.

Each file must match its sha256 or the build fails; zips are unpacked after the check. The
running container has no network (D133), so nothing is ever fetched at run time.
Standard library only:  python -I fetch_weights.py weights.json /opt/weights
"""

import hashlib
import json
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path


def fetch(url: str, digest: str, dest: Path) -> None:
    sha = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=120) as response, dest.open("wb") as out:
        while chunk := response.read(1 << 20):
            sha.update(chunk)
            out.write(chunk)
    if sha.hexdigest() != digest:
        dest.unlink()
        raise SystemExit(f"sha256 mismatch for {url}")


def safe_unzip(archive: Path, target: Path) -> None:
    root = target.resolve()
    with zipfile.ZipFile(archive) as zf:
        for member in zf.namelist():
            if not (root / member).resolve().is_relative_to(root):
                raise SystemExit(f"unsafe path in {archive.name}")
        zf.extractall(root)


def main(listing: str, out: str) -> None:
    target = Path(out)
    for entry in json.loads(Path(listing).read_text(encoding="utf-8"))["files"]:
        if "to" in entry:
            dest = (target / entry["to"]).resolve()
            if not dest.is_relative_to(target.resolve()):
                raise SystemExit("unsafe destination")
            dest.parent.mkdir(parents=True, exist_ok=True)
            fetch(entry["url"], entry["sha256"], dest)
        else:
            unpack = target / entry["unzip_to"]
            unpack.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory() as tmp:
                archive = Path(tmp) / "weights.zip"
                fetch(entry["url"], entry["sha256"], archive)
                safe_unzip(archive, unpack)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
