"""Bootstrap one local-only vault key without printing it or replacing an existing key."""
import base64
import os
from pathlib import Path
from secrets import token_bytes
import subprocess

from dotenv import dotenv_values

from backend.config import get_settings
from backend.vault import cipher

ROOT = Path(__file__).resolve().parents[1]
KEY = "APIWATCH_PROFILE_KEY"


def initialize() -> None:
    path = ROOT / ".env"
    if Path.cwd().resolve() != ROOT or path.is_symlink() or not path.is_file():
        raise RuntimeError("Run from the project root using its private development .env file.")
    if subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=ROOT, check=False).returncode != 0:
        raise RuntimeError("The local .env must be ignored by Git.")
    existing = dotenv_values(path)
    if KEY in existing and not existing[KEY] and not os.getenv(KEY):
        raise RuntimeError("Remove the empty example line before initialization.")
    if os.getenv(KEY) or existing.get(KEY):
        cipher(get_settings(), get_settings().profile_key_version)
        print("A configured profile key already exists. No changes.")
        return
    value = base64.b64encode(token_bytes(32)).decode("ascii")
    with path.open("ab") as stream:
        stream.write(f"\n{KEY}={value}\n".encode("ascii"))
    get_settings.cache_clear()
    cipher(get_settings(), get_settings().profile_key_version)
    print("Local profile key configured. Keep a private backup. Restart both processes.")


if __name__ == "__main__":
    try:
        initialize()
    except Exception as error:
        raise SystemExit(f"Key setup blocked ({type(error).__name__}). Check configuration without printing secrets.") from None
