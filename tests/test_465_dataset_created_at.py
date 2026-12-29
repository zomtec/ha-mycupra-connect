# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#465 — "Last snapshot received" could not show whether a NEW delivery came.

``last_snapshot_at`` is the time of our last successful poll. It moves on every
poll, also when the portal handed us the very same file again, so a user could
not tell a fresh delivery from a re-read. The listing's ``createdOn`` was only a
sort key. The connector now keeps the ``createdOn`` of the file it parsed as
``last_dataset_created_at``: it stays put on a re-read and jumps on a new file.
``last_snapshot_at`` keeps its meaning.
"""
from __future__ import annotations


from custom_components.mycupra_connect.sensor import _DATA_PRESENT_REQUIRED

def test_the_sensor_spawns_only_when_the_value_arrives():
    assert "last_dataset_created_at" in _DATA_PRESENT_REQUIRED


def test_the_sensor_description_reads_that_data_key():
    from custom_components.mycupra_connect.sensor import SENSOR_DESCRIPTIONS

    d = next(x for x in SENSOR_DESCRIPTIONS if x.key == "last_dataset_created_at")
    assert d.data_key == "last_dataset_created_at"
