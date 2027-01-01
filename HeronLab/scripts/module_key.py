"""The key that module packages are signed with (``ADR-009``).

    python scripts/module_key.py

Makes the key if there is none yet and prints its public half, which belongs in ``TRUSTED_KEYS``
in ``backend/core/module_package.py``. The private half stays in the user's folder: never commit
it or send it anywhere. Whoever has it can sign modules that every HeronLab accepts; without it
no new module version can be published, so keep a copy in a safe place.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

KEY_FILE = Path.home() / ".heronlab" / "module-signing-key.pem"


def create_key(path: Path) -> None:
    """Never replaces a key that is there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pem = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(pem)


def load_key(path: Path) -> Any:
    if not path.is_file():
        raise SystemExit(f"{path} is missing: make a key with scripts/module_key.py")
    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def public_key(private_key: Any) -> str:
    raw = private_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


if __name__ == "__main__":
    if not KEY_FILE.exists():
        create_key(KEY_FILE)
        print(f"New private key: {KEY_FILE}")
    print(f"Public key: {public_key(load_key(KEY_FILE))}")
