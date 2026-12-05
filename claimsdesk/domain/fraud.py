# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Fraud-signal engine: transparent rules plus a z-score anomaly on the estimate.

The output is a routing recommendation with reasons. There is no code path that
declines a claim; the strongest outcome is a referral to the Special Investigations Unit.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from claimsdesk.domain.damage import severity_from_text, zones_from_text
from claimsdesk.domain.models import DamageAssessment, FnolDraft, FraudAssessment, FraudSignal
from claimsdesk.domain.policy import Policy

FAST_TRACK_BELOW = 25.0
SIU_AT_OR_ABOVE = 50.0
_COMPARABLE_ZONES = {"front", "rear", "left", "right"}


@dataclass(frozen=True)
class SegmentStats:
    mean: float
    std: float


@lru_cache(maxsize=4)
def load_segment_stats(data_dir: Path) -> dict[str, SegmentStats]:
    raw = json.loads((data_dir / "claims_history_stats.json").read_text(encoding="utf-8"))
    return {k: SegmentStats(v["mean"], v["std"]) for k, v in raw["segments"].items()}


def _late_reporting(fnol: FnolDraft) -> FraudSignal | None:
    if not (fnol.incident_date and fnol.report_date):
        return None
    delay = (fnol.report_date - fnol.incident_date).days
    if delay > 30:
        return FraudSignal(code="late_reporting", weight=20,
                           reason=f"Reported {delay} days after the incident (over 30).")
    if delay > 7:
        return FraudSignal(code="late_reporting", weight=10,
                           reason=f"Reported {delay} days after the incident (over 7).")
    return None


def _recent_inception(fnol: FnolDraft, policy: Policy | None) -> FraudSignal | None:
    if not (policy and fnol.incident_date):
        return None
    age = (fnol.incident_date - policy.inception_date).days
    if 0 <= age <= 30:
        return FraudSignal(code="recent_inception", weight=20,
                           reason=f"Incident {age} days after the policy started.")
    if 30 < age <= 60:
        return FraudSignal(code="recent_inception", weight=8,
                           reason=f"Incident {age} days after the policy started.")
    return None


def _prior_frequency(fnol: FnolDraft, policy: Policy | None) -> FraudSignal | None:
    if not (policy and fnol.incident_date):
        return None
    window_start = fnol.incident_date - timedelta(days=730)
    n = sum(1 for c in policy.prior_claims if window_start <= c.date < fnol.incident_date)
    if n >= 3:
        return FraudSignal(code="prior_claims_frequency", weight=25,
                           reason=f"{n} prior claims in the last 24 months.")
    if n == 2:
        return FraudSignal(code="prior_claims_frequency", weight=15,
                           reason="2 prior claims in the last 24 months.")
    return None


def _narrative_mismatch(fnol: FnolDraft, damage: DamageAssessment | None) -> list[FraudSignal]:
    if not (damage and damage.parts and fnol.narrative):
        return []
    out: list[FraudSignal] = []
    told = set(zones_from_text(fnol.narrative or "")) & _COMPARABLE_ZONES
    seen = set(damage.impact_zones) & _COMPARABLE_ZONES
    if told and seen and not (told & seen):
        out.append(FraudSignal(
            code="narrative_photo_mismatch", weight=20,
            reason=(f"Narrative describes {', '.join(sorted(told))} impact but photos show "
                    f"{', '.join(sorted(seen))} damage."),
        ))
    if severity_from_text(fnol.narrative or "") == "minor" and damage.overall_severity == "severe":
        out.append(FraudSignal(
            code="severity_mismatch", weight=10,
            reason="Narrative describes minor damage but the photos show severe damage.",
        ))
    return out


def _theft_without_report(fnol: FnolDraft) -> FraudSignal | None:
    if str(fnol.incident_type) == "theft" and not fnol.police_report_number:
        return FraudSignal(code="theft_without_police_report", weight=10,
                           reason="Theft reported without a police report number.")
    return None


def anomaly_z(damage: DamageAssessment | None, stats: dict[str, SegmentStats]) -> float:
    if not damage or not damage.estimate.total:
        return 0.0
    s = stats.get(damage.estimate.segment)
    if not s or s.std <= 0:
        return 0.0
    return round((damage.estimate.total - s.mean) / s.std, 2)


def score_claim(
    fnol: FnolDraft,
    policy: Policy | None,
    damage: DamageAssessment | None,
    stats: dict[str, SegmentStats],
) -> FraudAssessment:
    signals = [
        s
        for s in (
            _late_reporting(fnol),
            _recent_inception(fnol, policy),
            _prior_frequency(fnol, policy),
            _theft_without_report(fnol),
        )
        if s
    ]
    signals.extend(_narrative_mismatch(fnol, damage))
    z = anomaly_z(damage, stats)
    if z > 2.0:
        signals.append(FraudSignal(
            code="estimate_outlier", weight=round(min(20.0, (z - 1.0) * 10.0), 1),
            reason=f"Estimate is {z:.1f} standard deviations above the segment average.",
        ))
    score = round(min(100.0, sum(s.weight for s in signals)), 1)
    if score >= SIU_AT_OR_ABOVE:
        band, route = "high", "siu_review"
    elif score >= FAST_TRACK_BELOW:
        band, route = "medium", "standard_review"
    else:
        band, route = "low", "fast_track"
    return FraudAssessment(score=score, band=band, route=route, signals=signals, anomaly_z=z)
