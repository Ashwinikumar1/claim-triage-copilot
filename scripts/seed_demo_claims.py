# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Run the deterministic pipeline over data/sample_claims.json and fill the claim store.

    uv run python scripts/seed_demo_claims.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from claimsdesk.domain.models import Fnol  # noqa: E402
from claimsdesk.pipeline import process_claim  # noqa: E402
from claimsdesk.services import get_services  # noqa: E402


def main() -> None:
    services = get_services()
    path = services.settings.data_dir / "sample_claims.json"
    claims = json.loads(path.read_text(encoding="utf-8"))["claims"]
    print(f"{'claim':<22} {'coverage':<18} {'payable':>9} {'fraud':>6}  route            recovery")
    for raw in claims:
        out = process_claim(services, Fnol.model_validate(raw))
        print(f"{out.claim_id:<22} {out.coverage.status:<18} {out.coverage.payable:>9,.2f} "
              f"{out.fraud.score:>6.0f}  {out.fraud.route:<16} "
              f"{out.subrogation.scenario if out.subrogation.opportunity else '-'}")
    print(f"\nSaved {len(claims)} claims to {services.settings.store_backend} store.")


if __name__ == "__main__":
    main()
