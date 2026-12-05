# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""PII / PHI detection and masking.

Two kinds of treatment:

* Contact and identity data (email, phone, card numbers, national ids, names introduced
  with "my name is ...") are swapped for stable tokens such as ``<PHONE_1>``. The real
  values live in a per-session vault so tools can still receive them, while the model
  only ever sees the tokens.
* Health information (diagnoses, injury descriptions, medical record numbers) is
  redacted irreversibly to ``[HEALTH_INFO]``. No tool in this system needs it; the FNOL
  only records *whether* someone was hurt.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_NATIONAL_ID = re.compile(r"\b\d{4}[ -]\d{4}[ -]\d{4}\b")
_PHONE = re.compile(r"(?<![\w-])\+?\d[\d ()-]{7,16}\d\b")
_NAME = re.compile(
    r"\b(?i:my name is|i am|i'm|this is|me llamo|je m'appelle|mein name ist)\s+"
    r"((?:[A-Z][a-zà-ÿ'-]+)(?:\s+[A-Z][a-zà-ÿ'-]+){0,2})"
)
_DOB = re.compile(
    r"\b(?:dob|date of birth|born on)[:\s]+\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}\b", re.IGNORECASE
)
_MRN = re.compile(r"\b(?:mrn|medical record(?: number)?|patient id)[:#\s]+[A-Z0-9-]{4,}\b",
                  re.IGNORECASE)
_HEALTH = re.compile(
    r"\b(?:diagnosed with [\w\s-]{3,40}?(?=[,.;]|$)|whiplash|concussion|fractur(?:e|ed)\s?\w*|"
    r"broken (?:arm|leg|rib|ribs|wrist|ankle|collarbone|nose)|laceration|sprain(?:ed)?\s?\w*|"
    r"hospitali[sz]ed|stitches|internal bleeding|pregnan(?:t|cy))",
    re.IGNORECASE,
)


_DATE_LIKE = re.compile(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}$|^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}$")


def _looks_like_phone(value: str) -> bool:
    return sum(c.isdigit() for c in value) >= 8 and not _DATE_LIKE.match(value.strip())


def _luhn_ok(number: str) -> bool:
    digits = [int(d) for d in number if d.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


class PiiVault:
    """Stable value <-> token mapping, serialisable into ADK session state."""

    def __init__(self, data: dict[str, str] | None = None):
        self.by_token: dict[str, str] = dict(data or {})
        self.by_value: dict[str, str] = {v: k for k, v in self.by_token.items()}

    def token_for(self, kind: str, value: str) -> str:
        if value in self.by_value:
            return self.by_value[value]
        n = sum(1 for t in self.by_token if t.startswith(f"<{kind}_")) + 1
        token = f"<{kind}_{n}>"
        self.by_token[token] = value
        self.by_value[value] = token
        return token

    def restore(self, text: str) -> str:
        for token, value in self.by_token.items():
            text = text.replace(token, value)
        return text

    def to_state(self) -> dict[str, str]:
        return dict(self.by_token)


def mask_text(text: str, vault: PiiVault | None = None) -> tuple[str, list[str]]:
    """Mask PII/PHI in `text`. Returns (masked_text, kinds_found)."""
    if not text:
        return text, []
    vault = vault if vault is not None else PiiVault()
    found: list[str] = []

    def sub(pattern: re.Pattern[str], kind: str, check: Callable[[str], bool] | None = None,
            group: int = 0) -> None:
        nonlocal text

        def repl(m: re.Match[str]) -> str:
            value = m.group(group)
            if check and not check(value):
                return m.group(0)
            found.append(kind)
            token = vault.token_for(kind, value)
            return m.group(0).replace(value, token) if group else token

        text = pattern.sub(repl, text)

    def redact(pattern: re.Pattern[str], kind: str) -> None:
        nonlocal text
        if pattern.search(text):
            found.append(kind)
            text = pattern.sub("[HEALTH_INFO]", text)

    redact(_MRN, "MRN")
    redact(_DOB, "DOB")
    redact(_HEALTH, "HEALTH")
    sub(_EMAIL, "EMAIL")
    sub(_SSN, "NATIONAL_ID")
    sub(_NATIONAL_ID, "NATIONAL_ID")
    sub(_CARD, "CARD", check=_luhn_ok)
    sub(_PHONE, "PHONE", check=_looks_like_phone)
    sub(_NAME, "NAME", group=1)
    return text, sorted(set(found))


def mask_obj(obj: Any, vault: PiiVault) -> tuple[Any, list[str]]:
    """Recursively mask every string inside dicts / lists (for function call payloads)."""
    if isinstance(obj, str):
        return mask_text(obj, vault)
    if isinstance(obj, dict):
        found: list[str] = []
        out = {}
        for k, v in obj.items():
            out[k], f = mask_obj(v, vault)
            found += f
        return out, found
    if isinstance(obj, list):
        found = []
        items = []
        for v in obj:
            item, f = mask_obj(v, vault)
            items.append(item)
            found += f
        return items, found
    return obj, []


def restore_obj(obj: Any, vault: PiiVault) -> Any:
    if isinstance(obj, str):
        return vault.restore(obj)
    if isinstance(obj, dict):
        return {k: restore_obj(v, vault) for k, v in obj.items()}
    if isinstance(obj, list):
        return [restore_obj(v, vault) for v in obj]
    return obj


def mask_name(name: str) -> str:
    """"Mira Castellane" -> "M*** C*******" for display surfaces."""
    return " ".join(p[0] + "*" * (len(p) - 1) for p in name.split() if p) or "unknown"


def mask_phone(phone: str) -> str:
    digits = [c for c in phone if c.isdigit()]
    return "*" * max(0, len(digits) - 2) + "".join(digits[-2:]) if digits else ""
