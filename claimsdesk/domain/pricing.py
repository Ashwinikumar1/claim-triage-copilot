# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Repair-vs-replace decisions and cost estimates from the fictional price table."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from claimsdesk.domain.models import CostEstimate, CostLine, DamagedPart, Severity

_SEVERITY_HOURS = {"minor": 0.5, "moderate": 1.0, "severe": 1.6}


@dataclass(frozen=True)
class PriceTable:
    raw: dict[str, Any]

    @property
    def currency(self) -> str:
        return self.raw["currency"]

    def segment_for(self, make_model: str | None) -> str:
        if make_model:
            for model, seg in self.raw["segment_by_model"].items():
                if model.lower() in make_model.lower():
                    return seg
        return "sedan"

    def part(self, name: str) -> dict[str, Any]:
        try:
            return self.raw["parts"][name]
        except KeyError as exc:
            raise ValueError(f"unknown part '{name}'") from exc

    def known_parts(self) -> list[str]:
        return sorted(self.raw["parts"])


@lru_cache(maxsize=4)
def load_price_table(data_dir: Path) -> PriceTable:
    with (data_dir / "parts_price_table.json").open(encoding="utf-8") as fh:
        return PriceTable(json.load(fh))


def decide_action(table: PriceTable, part: str, severity: Severity, segment: str) -> str:
    """Pick repair or replace for one part.

    Severe damage is always a replacement. Lamps and glass are repaired only for minor
    chips. Everything else is repaired while the repair labour stays under the
    configured share of the replacement price.
    """
    spec = table.part(part)
    if severity == "severe" or spec["material"] == "other":
        return "replace"
    if spec["material"] == "glass":
        return "repair" if severity == "minor" else "replace"
    rate = table.raw["labour_rate_per_hour"][segment]
    repair_cost = spec["repair_hours"] * _SEVERITY_HOURS[severity] * rate
    if spec["painted"]:
        repair_cost += table.raw["paint_per_panel"][segment]
    ratio = table.raw["repair_vs_replace_ratio"]
    return "replace" if repair_cost > ratio * spec["replace"][segment] else "repair"


def cost_line(table: PriceTable, dp: DamagedPart, segment: str) -> CostLine:
    spec = table.part(dp.part)
    rate = table.raw["labour_rate_per_hour"][segment]
    paint = table.raw["paint_per_panel"][segment] if spec["painted"] else 0.0
    if dp.action == "replace":
        parts_cost = float(spec["replace"][segment])
        labour = max(0.5, 0.3 * spec["repair_hours"]) * rate
    else:
        parts_cost = 0.0
        labour = spec["repair_hours"] * _SEVERITY_HOURS[dp.severity] * rate
        if dp.severity == "minor":
            paint *= 0.5
    return CostLine(
        part=dp.part,
        action=dp.action,
        parts_cost=round(parts_cost, 2),
        labour_cost=round(labour, 2),
        paint_cost=round(paint, 2),
    )


def estimate(table: PriceTable, parts: list[DamagedPart], segment: str) -> CostEstimate:
    lines = [cost_line(table, p, segment) for p in parts]
    parts_total = round(sum(line.parts_cost for line in lines), 2)
    labour_total = round(sum(line.labour_cost for line in lines), 2)
    paint_total = round(sum(line.paint_cost for line in lines), 2)
    return CostEstimate(
        currency=table.currency,
        segment=segment,
        lines=lines,
        parts_total=parts_total,
        labour_total=labour_total,
        paint_total=paint_total,
        total=round(parts_total + labour_total + paint_total, 2),
    )
