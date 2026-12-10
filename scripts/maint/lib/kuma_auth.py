"""Uptime Kuma login-candidate order (QFLX-126).

Kuma's admin password used to be the shared htpasswd password, so rotating the
shared password broke every Kuma script at once. An optional dedicated
`secrets/uptimekuma.password` is now tried first; when the file is absent the
order is exactly what it was: htpasswd.password, then shared-admin.password.
"""
from __future__ import annotations

KUMA_PASSWORD_NAMES = ("uptimekuma.password", "htpasswd.password", "shared-admin.password")


def kuma_password_candidates(read_secret):
    """Return [(secret_name, password), ...] in login order.

    `read_secret(name)` must raise FileNotFoundError for a missing file. An
    empty file is skipped so a blank uptimekuma.password cannot shadow the
    shared password.
    """
    out = []
    for name in KUMA_PASSWORD_NAMES:
        try:
            pw = read_secret(name)
        except FileNotFoundError:
            continue
        if pw:
            out.append((name, pw))
    return out
