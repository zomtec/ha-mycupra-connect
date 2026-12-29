# Copyright 2026 Prash Balan (@its-me-prash) — GNU AGPL v3.0-or-later
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exceptions of the vehicle client."""

from __future__ import annotations


class VehicleCommandError(Exception):
    """Remote command rejected or timed out.

    ``reason`` is prose written for the owner: it is shown in the UI and logged.
    """

    def __init__(self, command: str, reason: str = "") -> None:
        """Store the command and the reason next to the message."""
        msg = f"Command '{command}' failed"
        if reason:
            msg += f": {reason}"
        super().__init__(msg)
        self.command = command
        self.reason = reason
