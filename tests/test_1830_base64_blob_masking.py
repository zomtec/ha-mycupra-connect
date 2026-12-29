# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#1830 — the Scout's masker decoded hex and nothing else.

``_encoded_identifier`` exists because a hex blob can carry an identifier that
no plain-text pattern will ever see, and its docstring states the premise it was
built on: "Only hex is decoded, because that is the encoding the EU Data Act
export actually uses for its credential blobs."

#1830 (@autosklo, Audi Q4 Sportback e-tron) retired that premise. The export
also ships base64: ``viwi_DriverNotification_1.2.0_get_notifications`` arrives as
a base64 JSON array of the notifications shown to the driver. Base64 defeats
every rule beneath it — the plain-text patterns cannot match what is not plain
text — and the 80-character truncation then publishes whatever the first ~60
decoded bytes happen to be.

That is the #1690 failure one encoding over, and #1690's own comment is the
reason this is not filed as a nice-to-have: it records that the hex version
happened **five times**, was hand-redacted four times before anyone fixed the
masker, and that truncation is not redaction.

Nothing escaped in #1830. The cut landed inside a classification name, 57
decoded characters in, which is luck rather than a protection — a longer
notification list puts its content in those same bytes.

What counts as worth removing whole, in both encodings, is an identifier inside
the run or a decode that is almost entirely printable, i.e. the encoding was
carrying a document. The tests below pin both, and four of them pin what must
NOT be touched: the hex path's own labels and lengths, a value that merely looks
base64-ish, a base64 run that decodes to binary (its shape is the field-discovery
signal and survives), and ordinary values.
"""
from __future__ import annotations

import base64
import json


# The shape #1830 carried, rebuilt from the classification name visible in the
# issue. The values are invented — the point is that a DOCUMENT was in there.
_NOTIFICATIONS = [
    {
        "classification": ["PersistentDriverNotification"],
        "configuration": {"priority": 2, "dismissible": False},
        "text": "Service due in 1200 km",
    },
    {
        "classification": ["TransientDriverNotification"],
        "configuration": {"priority": 1, "dismissible": True},
        "text": "Charging cable connected",
    },
]
_DOC_B64 = base64.b64encode(json.dumps(_NOTIFICATIONS).encode()).decode()

class TestABase64DocumentIsRemovedWhole:

    def test_truncation_alone_would_not_have_been_enough(self) -> None:
        """The counter-factual, stated as a test: the first 77 characters — what
        the old 80-char truncation would have left — decode to readable content
        from the document. This is why the whole run goes."""
        head = _DOC_B64[:76]
        head = head[: len(head) // 4 * 4]
        decoded = base64.b64decode(head, validate=True)
        printable = sum(1 for b in decoded if 32 <= b < 127)
        assert printable / len(decoded) > 0.9
        assert b"classification" in decoded
