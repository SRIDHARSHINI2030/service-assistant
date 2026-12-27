"""Checks a password against the platform's hash: scrypt$N$r$p$salt$hash."""

import base64
import hashlib
import hmac
import secrets

# Checked when there is no such account. The answer then takes equally long and does not give away who has one.
NOBODY = "$".join(["scrypt", "131072", "8", "1", base64.b64encode(secrets.token_bytes(16)).decode(), base64.b64encode(secrets.token_bytes(32)).decode()])


def right(password, stored):
    _, n, r, p, salt, expected = (stored or NOBODY).split("$")
    wanted = base64.b64decode(expected)
    key = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=len(wanted), maxmem=256 * 1024 * 1024)
    return hmac.compare_digest(key, wanted) and bool(stored)
