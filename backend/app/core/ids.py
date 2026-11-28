"""Identifier generation.

Run IDs are human-readable, sortable by creation time, and unique:
``run_20261128_094012_a1b2c3``. Because run IDs become directory names, they
are validated against a strict pattern before ever touching the filesystem.
"""

import re
import secrets
from datetime import datetime, timezone

RUN_ID_PATTERN = re.compile(r"^run_\d{8}_\d{6}_[0-9a-f]{6}$")


def new_run_id(now: datetime | None = None) -> str:
    moment = now or datetime.now(timezone.utc)
    return f"run_{moment:%Y%m%d_%H%M%S}_{secrets.token_hex(3)}"


def new_id(prefix: str) -> str:
    """Opaque ID for other entities, e.g. ``doc_3f9a1c2b7e4d``."""
    return f"{prefix}_{secrets.token_hex(6)}"


def is_valid_run_id(run_id: str) -> bool:
    return bool(RUN_ID_PATTERN.fullmatch(run_id))
