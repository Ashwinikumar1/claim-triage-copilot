# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Scripted fake LLM for offline ADK tests."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

from google.adk.models import BaseLlm, LlmRequest, LlmResponse
from google.adk.models._capabilities import LlmCapabilities
from google.genai import types


def call(name: str, **args: Any) -> types.Content:
    """A model turn that calls one tool."""
    return types.Content(
        role="model", parts=[types.Part(function_call=types.FunctionCall(name=name, args=args))]
    )


def say(text: str) -> types.Content:
    """A model turn that replies with text."""
    return types.Content(role="model", parts=[types.Part(text=text)])


class ScriptedLlm(BaseLlm):
    """Returns pre-written turns in order and records every request it receives.

    One instance is shared by all agents in the graph, so the script is the exact
    sequence of model calls the whole conversation should make.
    """

    model: str = "scripted-fake"
    script: list[types.Content] = []
    requests: list[LlmRequest] = []
    agent_names: list[str] = []

    @property
    def capabilities(self) -> LlmCapabilities:
        return LlmCapabilities(output_schema_and_tools=True)

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        self.requests.append(llm_request)
        if not self.script:
            raise AssertionError("ScriptedLlm ran out of scripted turns")
        content = self.script.pop(0)
        yield LlmResponse(content=content.model_copy(deep=True), partial=False,
                          turn_complete=True)

    def request_text(self, index: int) -> str:
        """All text (including tool payloads) the model saw on call `index`."""
        out: list[str] = []
        req = self.requests[index]
        for c in req.contents or []:
            for p in c.parts or []:
                if p.text:
                    out.append(p.text)
                if p.function_call:
                    out.append(str(p.function_call.args))
                if p.function_response:
                    out.append(str(p.function_response.response))
        return "\n".join(out)
