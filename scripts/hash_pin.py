"""CLI helper to generate a salted PBKDF2 hash for LIVE_ACCESS_PIN_HASH."""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

# Allow running directly via `uv run python scripts/hash_pin.py`
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.utils.auth import LIVE_ACCESS_PIN_HASH_ENV, hash_passphrase  # noqa: E402


def generate_env_line(passphrase: str) -> str:
    """Return a ready-to-paste LIVE_ACCESS_PIN_HASH=... line for .env or Cloud Run."""
    hashed = hash_passphrase(passphrase)
    return f"{LIVE_ACCESS_PIN_HASH_ENV}={hashed}"


def main() -> int:
    print("Dad Fishing PWA — Owner Passphrase Hash Generator")
    print("Your passphrase will not be shown on screen.\n")

    first = getpass.getpass("Enter new owner passphrase: ")
    if not first.strip():
        print("Error: Passphrase cannot be empty.", file=sys.stderr)
        return 1

    second = getpass.getpass("Confirm owner passphrase: ")
    if first != second:
        print("Error: Passphrases do not match.", file=sys.stderr)
        return 1

    env_line = generate_env_line(first)
    print("\nSuccess! Copy the line below into your local .env or Cloud Run env vars:\n")
    print(env_line)
    print(
        "\nNote: Never commit .env or your passphrase to Git. "
        "Replacing LIVE_ACCESS_PIN_HASH automatically signs out all previously unlocked browsers."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())