"""Build time: DeepISLES's SEALS source at the pinned commit.

    fetch_source.py <destination>     fetch, compare with the pinned content, write
    fetch_source.py --print           only compute and print the content hash of the commit

The pin is the commit. CONTENT is a second check that the same files arrive: one SHA-256 over every
kept file's path and SHA-256, because GitHub may repack the archive itself. It was computed on
15 Dec 2026 from that commit, the one run on the laptop; it says the files are the same, not that
anyone reviewed them. `--print` recomputes it. Only `src/SEALS` and the licence are kept, and
nothing from them runs here."""

import hashlib
import io
import sys
import tarfile
import urllib.request
from pathlib import Path, PurePosixPath

COMMIT = "7658b608fc0d890cf14448ff3e58c47ad5c761e7"
URL = f"https://github.com/ezequieldlrosa/DeepIsles/archive/{COMMIT}.tar.gz"
CONTENT = "0209b98b8c41d9bbc9ccbc9cd7df69db82d073fba926758305e2810aa24ffe74"
MAX_BYTES = 64 << 20


def kept(name: str) -> str | None:
    """The path below the archive's top folder, for the files we keep; None for the rest."""
    parts = PurePosixPath(name).parts[1:]
    if not parts or ".." in parts:
        return None
    path = "/".join(parts)
    return path if path == "LICENSE" or path.startswith("src/SEALS/") else None


def read_archive(data: bytes) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            path = kept(member.name)
            if path is None or not member.isfile():
                continue
            opened = tar.extractfile(member)
            if opened is not None:
                files[path] = opened.read()
    return files


def content_hash(files: dict[str, bytes]) -> str:
    lines = "".join(f"{p} {hashlib.sha256(files[p]).hexdigest()}\n" for p in sorted(files))
    return hashlib.sha256(lines.encode()).hexdigest()


def download() -> bytes:
    with urllib.request.urlopen(URL, timeout=120) as response:
        data: bytes = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise SystemExit("the archive is larger than expected")
    return data


def main(argument: str) -> int:
    files = read_archive(download())
    digest = content_hash(files)
    if argument == "--print":
        print(digest)
        return 0
    if digest != CONTENT:
        raise SystemExit(f"DeepISLES {COMMIT[:8]} doesn't match the pinned content")
    for path, content in files.items():
        target = Path(argument) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    print(f"DeepISLES {COMMIT[:8]}: {len(files)} files, the pinned content")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: fetch_source.py <destination> | --print")
    raise SystemExit(main(sys.argv[1]))
