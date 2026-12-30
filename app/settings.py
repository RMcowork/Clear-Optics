"""Settings from .env and the environment. The environment wins."""

from __future__ import annotations

from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def read(env_file: Path, environ, prefixes: tuple) -> dict:
    """Only names starting with one of `prefixes` are taken."""
    found = {}
    try:
        lines = Path(env_file).read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        lines = []
    for line in lines:
        key, separator, value = line.strip().removeprefix("export ").partition("=")
        if not separator or not key.startswith(prefixes):
            continue
        value = value.strip()
        if value[:1] in ("'", '"') and value.endswith(value[:1]) and len(value) > 1:
            value = value[1:-1]
        else:
            value = value.split(" #")[0].strip()
        found[key.strip()] = value
    found.update({k: v for k, v in environ.items() if k.startswith(prefixes)})
    return found
