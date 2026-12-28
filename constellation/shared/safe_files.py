"""What from outside may be trusted: which files of a checkout an agent may see (never the ones that hold secrets,
never outside the root), and which repository URLs may be handed to git."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path

SKIPPED_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "target"}
# never listed, read or searched, whatever redaction would do with them
SECRET_DIRS = {".git", ".ssh", ".aws", ".gnupg"}
SECRET_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".keystore", ".jks", ".sqlite", ".db"}
SECRET_NAMES = {".npmrc", ".netrc", ".pypirc", ".htpasswd", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
SECRET_FILE = re.compile(r"(secret|credential)s?(\.(json|ya?ml|toml|env|txt|ini|cfg|properties))?$")


URL_RE = re.compile(r"^(https://|ssh://|git@)[A-Za-z0-9_.@:/~+-]+$")


def validate_repo_url(url: str) -> str:
    if not URL_RE.match(url) or url.startswith("-"):
        raise ValueError("repo_url must be an https://, ssh:// or git@ url")
    return url


def is_secret(relative: Path) -> bool:
    name = relative.name.lower()
    if name.startswith(".env"):
        return name not in (".env.example", ".env.sample")
    return (bool(SECRET_DIRS & set(relative.parts)) or relative.suffix.lower() in SECRET_SUFFIXES
            or name in SECRET_NAMES or name.endswith(".env") or bool(SECRET_FILE.search(name)))


def inside(root: str, relative: str) -> Path:
    """The real path of `relative` under `root`; refuses anything outside it (symlinks included) or secret."""
    base = Path(os.path.realpath(root))
    path = Path(os.path.realpath(base / (relative or ".")))
    if not path.is_relative_to(base):
        raise ValueError("that path is outside the repository")
    if is_secret(path.relative_to(base)):
        raise ValueError("that file may hold secrets and is never read")
    return path


def files(root: str, start: Path) -> Iterator[tuple[str, Path]]:
    """(relative path, real path) of every readable file under `start`, in order."""
    base = Path(os.path.realpath(root))
    for dirpath, dirnames, filenames in os.walk(start):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIPPED_DIRS | SECRET_DIRS)
        for name in sorted(filenames):
            relative = (Path(dirpath) / name).relative_to(base)
            try:
                real = inside(root, str(relative))  # a symlink may point outside, or at a secret
            except ValueError:
                continue
            yield str(relative), real
