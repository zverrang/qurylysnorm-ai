"""Login with passwords kept as PBKDF2 hashes in Streamlit Secrets: [users] login = "pbkdf2$..." """
from __future__ import annotations

import hashlib
import hmac
import secrets


def make_hash(password: str, iterations: int = 260_000) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations)
    return f"pbkdf2${iterations}${salt}${dk.hex()}"


def check(password: str, stored: str) -> bool:
    try:
        _, it, salt, digest = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(dk.hex(), digest)
    except (ValueError, TypeError):
        return False


if __name__ == "__main__":
    import getpass
    print(make_hash(getpass.getpass("Password: ")))
