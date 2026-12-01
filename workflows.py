"""Temporal workflow calling MCP services in order: RobotA -> Instrument1 -> RobotA -> Instrument2."""

from typing import Any

from mcp.types import TextContent
from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError
from temporalio.mcp import TemporalMCPClient

# MCP service names; must match the keys registered on the Worker via MCPPlugin.
ROBOT_A = "RobotA"
INSTRUMENT1 = "Instrument1"
INSTRUMENT2 = "Instrument2"

# If ANY MCP server fails, retry at least 5 times before failing the Workflow.
MAX_RETRIES = 5
MAX_ATTEMPTS = MAX_RETRIES + 1  # initial attempt + retries

# Pin temporalio-mcp Activity-level retry to a single attempt; retry policy is
# applied once in `_call_tool` so the two layers don't multiply.
_ACTIVITY_CONFIG = {"retry_policy": RetryPolicy(maximum_attempts=1)}


@workflow.defn
class RoboticLabWorkflow:
    """Drive a sample through RobotA, Instrument1, RobotA, Instrument2."""

    @workflow.run
    async def run(self, sample: str) -> list[str]:
        # Workflow-side proxies; MCP clients and transports live on the Worker.
        robot_a = _mcp(ROBOT_A)
        instrument1 = _mcp(INSTRUMENT1)
        instrument2 = _mcp(INSTRUMENT2)

        steps: list[str] = []

        # 1. RobotA
        steps.append(await _call_tool(robot_a, "move_to", {"target": INSTRUMENT1}))
        # 2. Instrument1
        steps.append(await _call_tool(instrument1, "measure", {"sample": sample}))
        # 3. RobotA
        steps.append(await _call_tool(robot_a, "move_to", {"target": INSTRUMENT2}))
        # 4. Instrument2
        steps.append(await _call_tool(instrument2, "measure", {"sample": sample}))

        return steps


def _mcp(name: str) -> TemporalMCPClient:
    return TemporalMCPClient(name, activity_config=_ACTIVITY_CONFIG)


async def _call_tool(mcp: TemporalMCPClient, tool: str, arguments: dict[str, Any]) -> str:
    """Call an MCP tool; retry ANY failure at least MAX_RETRIES times before failing the Workflow.

    A failure is either:
      * a tool result with `is_error=True` (this completes the Activity successfully;
        it is not retried by Temporal's policy, so we retry it here), or
      * `mcp.call_tool` raising (e.g. `MCPProtocolError`, transport/`ActivityError`).
    """
    last_error = ""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            result = await mcp.call_tool(tool, arguments)
        except Exception as exc:  # retry any MCP/Activity failure
            last_error = f"{type(exc).__name__}: {exc}"
        else:
            text = "\n".join(c.text for c in result.content if isinstance(c, TextContent))
            if not result.is_error:
                return text
            last_error = text or "tool returned is_error=True"

        if attempt < MAX_ATTEMPTS:
            workflow.logger.warning(
                "MCP tool %r on service %r failed (attempt %d/%d); retrying: %s",
                tool, mcp.name, attempt, MAX_ATTEMPTS, last_error,
            )

    raise ApplicationError(
        f"MCP tool {tool!r} on service {mcp.name!r} failed after {MAX_ATTEMPTS} attempts "
        f"({MAX_RETRIES} retries): {last_error}",
        non_retryable=True,
    )
