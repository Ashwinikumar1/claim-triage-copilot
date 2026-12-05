# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Agent graph.

    claims_router (LlmAgent)
    ├── fnol_agent
    ├── assessment_agent
    ├── coverage_agent
    ├── fraud_and_subrogation (SequentialAgent)
    │   ├── fraud_agent
    │   └── subrogation_agent
    └── summary_agent

`root_agent` is what `adk web`, `adk run` and `adk eval` load.
"""

from __future__ import annotations

from google.adk.agents import LlmAgent, SequentialAgent
from google.adk.models import BaseLlm
from google.genai import types

from claimsdesk import prompts
from claimsdesk.config import load_settings
from claimsdesk.guardrails.callbacks import (
    capture_turn_context,
    guard_model_input,
    guard_tool_call,
    restore_model_output,
    validate_tool_output,
)
from claimsdesk.tools.assessment import assess_vehicle_damage
from claimsdesk.tools.coverage import check_coverage, get_policy_clause, lookup_policy
from claimsdesk.tools.handoff import finalize_adjuster_handoff
from claimsdesk.tools.intake import get_claim_progress, get_fnol_status, record_fnol_details
from claimsdesk.tools.investigation import (
    detect_subrogation_opportunity,
    prepare_recovery_notice,
    score_fraud_signals,
)

_GENERATION = types.GenerateContentConfig(temperature=0.2, max_output_tokens=1024)


def _agent(name: str, description: str, instruction, tools, model, **kwargs) -> LlmAgent:
    return LlmAgent(
        name=name,
        model=model,
        description=description,
        instruction=instruction,
        tools=tools,
        generate_content_config=_GENERATION,
        before_agent_callback=capture_turn_context,
        before_model_callback=guard_model_input,
        after_model_callback=restore_model_output,
        before_tool_callback=guard_tool_call,
        after_tool_callback=validate_tool_output,
        **kwargs,
    )


def build_root_agent(model: str | BaseLlm | None = None) -> LlmAgent:
    """Build the full agent graph. Pass a BaseLlm to run it against a fake model."""
    model = model or load_settings().model

    fnol_agent = _agent(
        "fnol_agent",
        "Collects first notice of loss details from the claimant, validates them and asks "
        "follow-up questions in the claimant's language.",
        prompts.fnol_instruction,
        [get_fnol_status, record_fnol_details],
        model,
    )
    assessment_agent = _agent(
        "assessment_agent",
        "Assesses vehicle damage from uploaded photos and prices repair or replacement.",
        prompts.assessment_instruction,
        [assess_vehicle_damage, get_fnol_status],
        model,
    )
    coverage_agent = _agent(
        "coverage_agent",
        "Explains what the policy covers for this claim, with clause citations, deductible, "
        "depreciation and payable amount.",
        prompts.coverage_instruction,
        [check_coverage, lookup_policy, get_policy_clause],
        model,
    )
    fraud_agent = _agent(
        "fraud_agent",
        "Scores fraud indicators and recommends a review route. Never declines.",
        prompts.fraud_instruction,
        [score_fraud_signals],
        model,
        disallow_transfer_to_parent=True,
        disallow_transfer_to_peers=True,
    )
    subrogation_agent = _agent(
        "subrogation_agent",
        "Finds third-party liability and drafts a recovery notice.",
        prompts.subrogation_instruction,
        [detect_subrogation_opportunity, prepare_recovery_notice],
        model,
        disallow_transfer_to_parent=True,
        disallow_transfer_to_peers=True,
    )
    fraud_and_subrogation = SequentialAgent(
        name="fraud_and_subrogation",
        description="Runs the fraud-signal check and then the subrogation check on a claim.",
        sub_agents=[fraud_agent, subrogation_agent],
    )
    summary_agent = _agent(
        "summary_agent",
        "Writes the adjuster hand-off with next actions and saves it to the dashboard.",
        prompts.summary_instruction,
        [finalize_adjuster_handoff, get_claim_progress],
        model,
    )
    return _agent(
        "claims_router",
        "Front door of the Larkspur Mutual claims desk; routes to the right specialist.",
        prompts.router_instruction,
        [get_claim_progress],
        model,
        sub_agents=[fnol_agent, assessment_agent, coverage_agent, fraud_and_subrogation,
                    summary_agent],
    )


root_agent = build_root_agent()
