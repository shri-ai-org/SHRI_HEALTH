"""Writes requirements.lock: a subset of infra/imaging-ai/requirements.lock, with the same versions
and hashes.

    python3 infra/deepisles/make_lock.py > infra/deepisles/requirements.lock

It starts from requirements.in, follows each package's declared dependencies at the version the
imaging-ai lock pins (from PyPI's JSON API; torch's are listed here, because its wheel comes from
PyTorch's own index), and copies those entries unchanged. It adds no version or hash of its own
and stops if a needed package isn't in that lock. Nothing is installed. Needs `packaging`."""

import json
import re
import sys
import urllib.request
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "imaging-ai" / "requirements.lock"
# The image's Python (Dockerfile), for the dependencies' environment markers.
TARGET = {
    "python_version": "3.13", "python_full_version": "3.13.17", "sys_platform": "linux",
    "platform_system": "Linux", "platform_machine": "x86_64", "os_name": "posix",
    "implementation_name": "cpython", "platform_python_implementation": "CPython", "extra": "",
}
TORCH_NEEDS = ("filelock", "typing-extensions", "sympy", "networkx", "jinja2", "fsspec", "setuptools")
PINNED = re.compile(r"^([A-Za-z0-9_.-]+)==([^ \\]+)")
BY_URL = re.compile(r"^([A-Za-z0-9_.-]+) @ \S+?-([0-9][0-9.]*)")


def entries(lock: str) -> dict[str, tuple[str, list[str]]]:
    """Each package's version and its lines, as they stand in the lock."""
    found: dict[str, tuple[str, list[str]]] = {}
    name = ""
    for line in lock.splitlines():
        match = PINNED.match(line) or BY_URL.match(line)
        if match:
            name = canonicalize_name(match[1])
            found[name] = (match[2], [line])
        elif name and line.startswith("    "):
            found[name][1].append(line)
    return found


def needs(name: str, version: str) -> list[str]:
    if name == "torch":
        return list(TORCH_NEEDS)
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=60) as r:
        declared = json.load(r)["info"]["requires_dist"] or []
    wanted = [Requirement(text) for text in declared]
    return [r.name for r in wanted if r.marker is None or r.marker.evaluate(TARGET)]


def main() -> int:
    available = entries(SOURCE.read_text(encoding="utf-8"))
    lines = (HERE / "requirements.in").read_text(encoding="utf-8").splitlines()
    todo = [canonicalize_name(x.strip()) for x in lines if x.strip() and not x.startswith("#")]
    chosen: set[str] = set()
    while todo:
        name = todo.pop()
        if name in chosen:
            continue
        if name not in available:
            raise SystemExit(f"{name} is needed but isn't in {SOURCE.name}")
        chosen.add(name)
        todo += [canonicalize_name(n) for n in needs(name, available[name][0])]
    print("# Written by make_lock.py: a subset of infra/imaging-ai/requirements.lock, same versions")
    print("# and hashes. Don't edit by hand; change requirements.in and run it again.")
    for name in sorted(chosen):
        print("\n".join(available[name][1]))
    print(f"{len(chosen)} of {len(available)} packages", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
