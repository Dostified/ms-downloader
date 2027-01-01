"""Update MS Downloader version across Python package and browser extensions."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def bump_version(raw_version: str) -> str:
    clean = raw_version.strip().lstrip("vV")
    if not clean or not re.fullmatch(r"\d+(?:\.\d+)*", clean):
        raise ValueError(f"Invalid version format: {raw_version!r} (expected e.g. 2.5 or 2.6.0)")

    init_py = ROOT / "msdownloader" / "__init__.py"
    text = init_py.read_text(encoding="utf-8")
    updated, count = re.subn(
        r'(__version__\s*=\s*")[^"]+(")',
        rf"\g<1>{clean}\2",
        text,
        count=1,
    )
    if count != 1:
        raise RuntimeError("Could not locate __version__ in msdownloader/__init__.py")
    init_py.write_text(updated, encoding="utf-8")

    for manifest in (
        ROOT / "extension" / "manifest.json",
        ROOT / "extension-firefox" / "manifest.json",
    ):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["version"] = clean
        manifest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    return clean


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print("Usage: python -m msdownloader.bump_version <version>", file=sys.stderr)
        return 1
    try:
        new_ver = bump_version(args[0])
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Updated version to v{new_ver}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
