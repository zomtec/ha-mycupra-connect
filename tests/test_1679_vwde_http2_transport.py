# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1679 — the volkswagen.de authproxy only answers over HTTP/2.

Over HTTP/1.1 every ``/app/authproxy/*`` path returns 502, so the channel was
dead for everyone while browsers worked. @eurojojo proved it with a client
matrix (curl over h2 → 302, ``curl --http1.1`` / urllib / aiohttp with
byte-identical headers → 502), @fschulte2812 (#1313) got the whole channel back
with an h2 transport including the plug-in-hybrid charge level, and @Joassens
(#1659) confirmed credential login plus e-mail code over h2. aiohttp 3.13.5
speaks HTTP/1.1 only — the string "http2" does not occur anywhere in the
package — so the transport has to come from elsewhere.

These tests exercise the PLUMBING, which is the part that can be wrong: the
cookie bridge to the aiohttp jar (so persisted cookies keep working), the
redirect chain and its history, the body handling across a 303 vs a 307, and
the exception mapping onto the errors the call sites already catch. Protocol
negotiation itself is httpx's job and is not re-tested here.
"""
from __future__ import annotations

import ssl



def test_the_two_alpn_buckets_are_genuinely_different_objects() -> None:
    """The premise the fix rests on, checked before the fix is checked.

    HA 2026.2 keys the context cache on the ALPN set (core PR #161330). That is
    the whole reason we may now ask HA for a context at all: the one we get for
    ``h2`` is a DIFFERENT object from the ``http/1.1`` one its aiohttp
    connector uses, so httpx mutating ours cannot reach aiohttp's.

    If a future HA collapsed those two into one object, the test below would
    still pass while #1679 came back process-wide — so the bucketing itself is
    asserted here rather than assumed.
    """
    from homeassistant.util.ssl import (
        SSL_ALPN_HTTP11,
        SSL_ALPN_HTTP11_HTTP2,
        SSLCipherList,
        client_context,
    )

    h2 = client_context(SSLCipherList.PYTHON_DEFAULT, SSL_ALPN_HTTP11_HTTP2)
    h11 = client_context(SSLCipherList.PYTHON_DEFAULT, SSL_ALPN_HTTP11)
    assert isinstance(h2, ssl.SSLContext)
    assert h2 is not h11, (
        "HA no longer buckets its SSL contexts per ALPN set — handing httpx a "
        "context aiohttp also uses reintroduces #1679 for the whole process"
    )
    # Cached, so no certificate is read per request chain.
    assert client_context(SSLCipherList.PYTHON_DEFAULT, SSL_ALPN_HTTP11_HTTP2) is h2
