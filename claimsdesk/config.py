# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Runtime settings, read once from the environment.

Every live integration (Gemini vision, Firestore) is opt-in through an env flag so the
default path is fully offline and deterministic.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent
DEFAULT_DATA_DIR = REPO_ROOT / "data"


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    model: str
    vision_model: str
    live_vision: bool
    store_backend: str
    sqlite_path: Path
    data_dir: Path
    firestore_collection: str
    today_override: date | None

    @property
    def today(self) -> date:
        return self.today_override or date.today()


def load_settings() -> Settings:
    data_dir = Path(os.getenv("CLAIMSDESK_DATA_DIR") or DEFAULT_DATA_DIR)
    today_raw = os.getenv("CLAIMSDESK_TODAY", "").strip()
    return Settings(
        model=os.getenv("CLAIMSDESK_MODEL") or "gemini-2.5-flash",
        vision_model=os.getenv("CLAIMSDESK_VISION_MODEL") or "gemini-2.5-flash",
        live_vision=_flag("CLAIMSDESK_LIVE_VISION"),
        store_backend=(os.getenv("CLAIMSDESK_STORE") or "sqlite").lower(),
        sqlite_path=Path(os.getenv("CLAIMSDESK_SQLITE_PATH") or REPO_ROOT / "claims.db"),
        data_dir=data_dir,
        firestore_collection=os.getenv("CLAIMSDESK_FIRESTORE_COLLECTION") or "claims",
        today_override=date.fromisoformat(today_raw) if today_raw else None,
    )
