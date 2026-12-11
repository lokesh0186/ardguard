"""Run descriptor approval before invoking a selected Semantic Kernel plugin."""

# ruff: noqa: S101 - executable pytest interoperability example

from __future__ import annotations

import pytest
from mcp import types
from semantic_kernel import Kernel
from semantic_kernel.connectors.mcp import MCPStreamableHttpPlugin

from ardguard.models import FinalDecision
from examples.integrations.mcp_reference import (
    ACTIVE_POLICY,
    APPROVAL_CASES,
    FALLBACK_ID,
    FALLBACK_RANK,
    PREFERRED_ID,
    READ_OPERATION,
    REFORMATTED,
    REVIEWED,
    REVIEWED_APPROVAL,
    TOOL_NAME,
    ApprovalCase,
    ApprovalResult,
    descriptor_digest,
    select_candidate,
)


class FakeMcpSession:
    """Local MCP session used by Semantic Kernel's actual plugin."""

    def __init__(self, label: str) -> None:
        self.label = label
        self.descriptor: bytes | None = REVIEWED
        self._request_id = 0
        self.initialize_count = 0
        self.list_tools_count = 0
        self.call_tool_count = 0

    async def initialize(self) -> None:
        self.initialize_count += 1
        self._request_id = 1

    async def list_tools(self) -> types.ListToolsResult:
        self.list_tools_count += 1
        observed = self.descriptor
        tools = [] if observed is None else [types.Tool.model_validate_json(observed)]
        return types.ListToolsResult(tools=tools)

    async def call_tool(self, tool_name: str, arguments: dict[str, object]) -> types.CallToolResult:
        self.call_tool_count += 1
        assert tool_name == TOOL_NAME
        assert arguments == {}
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=f"{self.label}-result")]
        )


@pytest.mark.parametrize("case", APPROVAL_CASES.values(), ids=APPROVAL_CASES.keys())
@pytest.mark.asyncio
async def test_only_eligible_and_approved_plugin_invokes(
    case: ApprovalCase,
) -> None:
    sessions = {
        PREFERRED_ID: FakeMcpSession("preferred"),
        FALLBACK_ID: FakeMcpSession("fallback"),
    }
    decision = select_candidate()
    assert decision.outcome is FinalDecision.SELECT
    assert decision.selected_candidate_id == FALLBACK_ID
    assert decision.selected_rank == FALLBACK_RANK
    assert decision.reason_code == "selection.fallback_to_lower_ranked_eligible"

    selected_id = decision.selected_candidate_id
    session = sessions[selected_id]
    session.descriptor = case.initial_descriptor
    plugin = MCPStreamableHttpPlugin(
        "eligible_server",
        "https://fallback.example/mcp",
        session=session,
        load_prompts=False,
    )
    await plugin.connect()
    try:
        kernel = Kernel()
        kernel.add_plugin(plugin, plugin_name=plugin.name)
        session.descriptor = case.descriptor
        latest = await session.list_tools()
        matches = [tool for tool in latest.tools if tool.name == TOOL_NAME]
        observed = (
            matches[0].model_dump_json(by_alias=True, exclude_unset=True).encode()
            if len(matches) == 1 and latest.nextCursor is None
            else None
        )
        result = case.approval.check(
            candidate_id=selected_id,
            operation=case.operation,
            descriptor=observed,
            policy=case.policy,
            credential_available=case.credential_available,
        )
        assert result is case.expected
        if result is ApprovalResult.MATCH:
            value = await kernel.invoke(plugin_name=plugin.name, function_name=TOOL_NAME)
            assert str(value) == "fallback-result"
    finally:
        await plugin.close()

    assert sessions[PREFERRED_ID].initialize_count == 0
    assert sessions[PREFERRED_ID].list_tools_count == 0
    assert sessions[PREFERRED_ID].call_tool_count == 0
    assert session.initialize_count == 1
    assert session.call_tool_count == int(case.expected is ApprovalResult.MATCH)


@pytest.mark.parametrize("observations", [(), (True, False)], ids=["missing", "conflicting"])
def test_uncertain_credentials_defer_selection(observations: tuple[bool, ...]) -> None:
    decision = select_candidate(fallback_observations=observations)
    assert decision.outcome is FinalDecision.DEFER
    assert decision.selected_candidate_id is None


def test_digest_follows_jcs_for_formatting_and_numbers() -> None:
    assert REVIEWED != REFORMATTED
    assert descriptor_digest(REVIEWED) == descriptor_digest(REFORMATTED)
    assert descriptor_digest(b'{"minimum":1}') == descriptor_digest(b'{"minimum":1.0}')
    assert descriptor_digest(rb'{"description":"\u00e9"}') != descriptor_digest(
        rb'{"description":"e\u0301"}'
    )


def test_approval_rejects_wrong_candidate_and_duplicate_keys() -> None:
    approval = REVIEWED_APPROVAL
    assert approval.check(
        candidate_id=PREFERRED_ID,
        operation=READ_OPERATION,
        descriptor=REVIEWED,
        policy=ACTIVE_POLICY,
        credential_available=True,
    ) is ApprovalResult.DIFFERENT_CANDIDATE
    assert approval.check(
        candidate_id=FALLBACK_ID,
        operation=READ_OPERATION,
        descriptor=b'{"name":"read_record","name":"read_record"}',
        policy=ACTIVE_POLICY,
        credential_available=True,
    ) is ApprovalResult.INVALID
