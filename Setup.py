"""
Setup.py
Secure API key bootstrap for ORBIT.

The key is never hard-coded.  Resolution order:

    1. the ORBIT_KEYRING service (Windows Credential Manager) - preferred
    2. the GOOGLE_API_KEY entry of the local .env file
    3. an interactive console prompt (only when no key is available yet)

Usage:  from Setup import get_or_prompt_api_key
"""
import os
import sys

from dotenv import load_dotenv

load_dotenv()

KEYRING_SERVICE = "ORBIT"
KEYRING_USER = "GOOGLE_API_KEY"


def _keyring():
    try:
        import keyring

        return keyring
    except Exception:
        return None


def _from_keyring():
    kr = _keyring()
    if kr is None:
        return None
    try:
        value = kr.get_password(KEYRING_SERVICE, KEYRING_USER)
        if value:
            return value.strip()
    except Exception:
        return None
    return None


def _from_env():
    value = os.getenv("GOOGLE_API_KEY")
    if value:
        value = value.strip().strip('"').strip("'")
    return value or None


def _write_keyring(value):
    kr = _keyring()
    if kr is None:
        return False
    try:
        kr.set_password(KEYRING_SERVICE, KEYRING_USER, value)
        return True
    except Exception:
        return False


def get_or_prompt_api_key() -> str:
    """Return the Google API key for ORBIT, prompting only when unavoidable."""
    key = _from_keyring() or _from_env()
    if key:
        os.environ["GOOGLE_API_KEY"] = key
        return key

    print("")
    print("=" * 68)
    print("  ORBIT :: NO GOOGLE_API_KEY FOUND")
    print("=" * 68)
    print("  1. Paste your key from https://aistudio.google.com/apikey")
    print("  2. It is stored in the Windows Credential Manager, never in code.")
    print("  3. You can also drop it into the .env file next to agent.py:")
    print("         GOOGLE_API_KEY=your_key_here")
    print("=" * 68)
    try:
        key = input("  Google API key > ").strip().strip('"').strip("'")
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("ORBIT cannot start without a Google API key.")

    if not key:
        raise SystemExit("ORBIT cannot start without a Google API key.")

    _write_keyring(key)
    os.environ["GOOGLE_API_KEY"] = key
    return key


if __name__ == "__main__":
    value = get_or_prompt_api_key()
    print(f"ORBIT key loaded: {value[:6]}...{value[-4:]}")
    sys.exit(0)
