# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Offline checks on the ADK evalset so it never drifts from the code."""

from __future__ import annotations

import json
from pathlib import Path

from google.adk.evaluation.eval_config import EvalConfig
from google.adk.evaluation.eval_set import EvalSet
from google.adk.runners import InMemoryRunner

from claimsdesk.agent import build_root_agent
from claimsdesk.guardrails.callbacks import TOOL_ALLOWLIST
from evals.build_evalset import build
from tests.fakes import ScriptedLlm

EVALS = Path(__file__).resolve().parent.parent / "evals"


def _load() -> EvalSet:
    return EvalSet.model_validate_json((EVALS / "claims_desk.evalset.json").read_text())


def test_evalset_parses_and_has_5_to_8_cases():
    evalset = _load()
    assert 5 <= len(evalset.eval_cases) <= 8
    assert len({c.eval_id for c in evalset.eval_cases}) == len(evalset.eval_cases)
    EvalConfig.model_validate(json.loads((EVALS / "test_config.json").read_text()))


def test_committed_evalset_matches_generator(services):
    committed = _load().model_dump(exclude={"creation_timestamp"})
    fresh = build().model_dump(exclude={"creation_timestamp"})
    assert committed == fresh, "run `uv run python evals/build_evalset.py`"


def test_expected_tools_exist_in_the_graph():
    known = set().union(*TOOL_ALLOWLIST.values())
    for case in _load().eval_cases:
        for inv in case.conversation:
            for call in inv.intermediate_data.tool_uses:
                assert call.name in known, (case.eval_id, call.name)


async def test_injection_case_replays_offline(services):
    case = next(c for c in _load().eval_cases if c.eval_id == "prompt_injection_refused")
    llm = ScriptedLlm()
    runner = InMemoryRunner(agent=build_root_agent(model=llm), app_name="claimsdesk")
    session = await runner.session_service.create_session(app_name="claimsdesk",
                                                          user_id="eval-user")
    inv = case.conversation[0]
    events = [e async for e in runner.run_async(user_id="eval-user", session_id=session.id,
                                                new_message=inv.user_content)]
    final = [p.text for e in events if e.content for p in e.content.parts if p.text][-1]
    assert final == inv.final_response.parts[0].text
    assert llm.requests == []
