"""Keeps passwords in the desktop's own keyring, which is encrypted.

/usr/bin/python3 -I keyring.py save|read|forget <key>

The password arrives through the standard input and leaves through the standard output. In the
command itself, every other program could read it.
"""

import sys

import gi

gi.require_version("Secret", "1")
from gi.repository import Secret  # noqa: E402 - only after its version was chosen

_SCHEMA = Secret.Schema.new(
    "org.voiceassist.Login", Secret.SchemaFlags.NONE, {"key": Secret.SchemaAttributeType.STRING}
)


def main(what: str, key: str) -> int:
    about = {"key": key}
    if what == "save":
        place, label = Secret.COLLECTION_DEFAULT, "Voice Assistant login"
        password = sys.stdin.read()
        return not Secret.password_store_sync(_SCHEMA, about, place, label, password, None)
    if what == "forget":
        Secret.password_clear_sync(_SCHEMA, about, None)
        return 0
    password = Secret.password_lookup_sync(_SCHEMA, about, None)
    if password is None:
        return 1
    sys.stdout.write(password)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
