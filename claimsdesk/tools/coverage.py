# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Coverage tools: policy lookup, clause retrieval and coverage decision."""

from __future__ import annotations

import re
from typing import Any

from google.adk.tools import ToolContext

from claimsdesk import state_keys as sk
from claimsdesk.domain.coverage import CoverageInputs, evaluate_coverage, explain
from claimsdesk.domain.coverage import materials_from_table as _materials
from claimsdesk.domain.models import DamageAssessment
from claimsdesk.guardrails.pii import mask_name
from claimsdesk.services import get_services
from claimsdesk.tools._state import error, load, load_fnol, ok, save

_CLAUSE_ID = re.compile(r"^\d{1,2}\.\d{1,2}$")


def lookup_policy(policy_number: str) -> dict[str, Any]:
    """Look up a Larkspur policy schedule: product, period, vehicle, deductible,
    sum insured and add-ons.

    Args:
        policy_number: Policy number such as LMI-PV-100231.
    """
    policy = get_services().policies.get(policy_number)
    if policy is None:
        return error(f"No policy found with number {policy_number}.")
    return ok({
        "policy_number": policy.policy_number,
        "holder": mask_name(policy.holder_name),
        "product": "comprehensive" if policy.product == "PV" else "third party only",
        "wording": policy.wording,
        "vehicle": (f"{policy.vehicle_make_model} ({policy.vehicle_year}) "
                    f"{policy.vehicle_registration}"),
        "period": f"{policy.inception_date} to {policy.expiry_date}",
        "deductible": policy.deductible,
        "sum_insured": policy.sum_insured,
        "add_ons": policy.add_ons,
        "prior_claims_count": len(policy.prior_claims),
    })


def get_policy_clause(clause_id: str, policy_number: str = "LMI-PV-100231") -> dict[str, Any]:
    """Return the exact wording of one policy clause so you can quote it.

    Args:
        clause_id: Clause number such as "5.2" or "6.1".
        policy_number: The policy whose wording to read.
    """
    if not _CLAUSE_ID.match(clause_id.strip()):
        return error("clause_id must look like 5.2")
    repo = get_services().policies
    policy = repo.get(policy_number)
    if policy is None:
        return error(f"No policy found with number {policy_number}.")
    clause = repo.wording(policy.wording).get(clause_id.strip())
    if clause is None:
        return error(f"Clause {clause_id} does not exist in wording {policy.wording}.")
    return ok(clause.model_dump())


def check_coverage(tool_context: ToolContext) -> dict[str, Any]:
    """Decide whether the current claim is covered and how much is payable.

    Reads the FNOL and damage assessment from the claim file, applies the policy
    period, product type, exclusions, add-ons, depreciation and deductible, and
    returns a decision where every finding carries clause citations. Run the damage
    assessment first so the amounts are filled in.
    """
    services = get_services()
    fnol = load_fnol(tool_context)
    if not fnol.policy_number:
        return error("No policy number on the claim yet.")
    damage = load(tool_context, sk.DAMAGE, DamageAssessment)
    decision = evaluate_coverage(
        services.policies,
        CoverageInputs(fnol=fnol, damage=damage),
        _materials(services.prices.raw["parts"]),
    )
    save(tool_context, sk.COVERAGE, decision)
    return ok(decision, explanation=explain(decision),
              note=None if damage else "No damage assessment yet; amounts are zero.")
