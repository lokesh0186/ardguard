"""Run the same approval check with a client-owned Agent Framework MCP tool."""

# ruff: noqa: S101 - executable pytest interoperability example

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from agent_framework import MCPStreamableHTTPTool
from mcp import Client, types
from mcp.server import Server

from ardguard.models import FinalDecision
from examples.integrations.mcp_reference import (
    APPROVAL_CASES,
    FALLBACK_ID,
    FALLBACK_RANK,
    PREFERRED_ID,
    READ_OPERATION,
    REVIEWED,
    TOOL_NAME,
    Approval,
    ApprovalResult,
    descriptor_digest,
    select_candidate,
)


class LocalMcpServer:
    """In-memory MCP server with observable list and call counts."""

    def __init__(self, name: str) -> None:
        self.descriptor: bytes | None = REVIEWED
        self.connection_count = 0
        self.list_count = 0
        self.call_count = 0
        self.server = Server(
            name,
            lifespan=self.connected,
            on_list_tools=self.list_tools,
            on_call_tool=self.call_tool,
        )

    @asynccontextmanager
    async def connected(self, _server: Server) -> AsyncIterator[None]:
        self.connection_count += 1
        yield

    async def list_tools(self, _context, _params) -> types.ListToolsResult:
        self.list_count += 1
        descriptor = self.descriptor
        tools = [] if descriptor is None else [types.Tool.model_validate_json(descriptor)]
        return types.ListToolsResult(tools=tools)

    async def call_tool(
        self, _context, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        self.call_count += 1
        assert params.name == TOOL_NAME
        assert not params.arguments
        return types.CallToolResult(
            content=[types.TextContent(type="text", text="fallback-result")]
        )


@pytest.mark.parametrize(("descriptor", "operation", "expected"), APPROVAL_CASES)
@pytest.mark.asyncio
async def test_only_selected_and_approved_tool_invokes(
    descriptor: bytes | None, operation: str, expected: ApprovalResult
) -> None:
    servers = {
        PREFERRED_ID: LocalMcpServer("preferred"),
        FALLBACK_ID: LocalMcpServer("fallback"),
    }
    decision = select_candidate()
    assert decision.outcome is FinalDecision.SELECT
    assert decision.selected_candidate_id == FALLBACK_ID
    assert decision.selected_rank == FALLBACK_RANK

    selected_id = decision.selected_candidate_id
    selected = servers[selected_id]
    approval = Approval(FALLBACK_ID, READ_OPERATION, descriptor_digest(REVIEWED))
    async with Client(server=selected.server) as client:
        framework_tool = MCPStreamableHTTPTool(
            "eligible_server",
            mcp_client=client,
            allowed_tools=[TOOL_NAME],
            load_prompts=False,
        )
        async with framework_tool:
            selected.descriptor = descriptor
            previous_lists = selected.list_count
            latest = await client.list_tools(cache_mode="bypass")
            assert selected.list_count > previous_lists
            matches = [tool for tool in latest.tools if tool.name == TOOL_NAME]
            observed = (
                matches[0].model_dump_json(by_alias=True, exclude_unset=True).encode()
                if len(matches) == 1 and latest.next_cursor is None
                else None
            )
            outcome = approval.check(
                candidate_id=selected_id,
                operation=operation,
                descriptor=observed,
            )
            assert outcome is expected
            if outcome is ApprovalResult.MATCH:
                output = await framework_tool.call_tool(TOOL_NAME)
                assert isinstance(output, list)
                assert output[0].text == "fallback-result"

    assert servers[PREFERRED_ID].connection_count == 0
    assert servers[PREFERRED_ID].list_count == 0
    assert servers[PREFERRED_ID].call_count == 0
    assert selected.call_count == int(expected is ApprovalResult.MATCH)
