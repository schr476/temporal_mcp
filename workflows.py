"""Temporal workflow calling MCP services in order: RobotA -> Well Plate Dispenser -> RobotA -> Opentrons Flex."""

from datetime import timedelta
from typing import Any

from mcp.types import TextContent
from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError
from temporalio.mcp import TemporalMCPClient

# MCP service names; must match the keys registered on the Worker via MCPPlugin.
ROBOT_A = "RobotA"
WELL_PLATE_DISPENSER = "Well Plate Dispenser"
OPENTRONS_FLEX = "Opentrons Flex"
ISSAC_ROBOT = "IssacRobot"

# If ANY MCP server fails, retry at least 5 times before failing the Workflow.
MAX_RETRIES = 5
MAX_ATTEMPTS = MAX_RETRIES + 1  # initial attempt + retries

# temporalio-mcp's default Start-To-Close timeout is 1 minute; RobotA takes a
# random 1-2 minutes, so RobotA needs a longer timeout than the 120s max.
ROBOT_A_START_TO_CLOSE = timedelta(minutes=3)

# Pin temporalio-mcp Activity-level retry to a single attempt; retry policy is
# applied once in `_call_tool` so the two layers don't multiply.
def _activity_config(*, start_to_close_timeout: timedelta | None = None) -> dict[str, Any]:
    config: dict[str, Any] = {"retry_policy": RetryPolicy(maximum_attempts=1)}
    if start_to_close_timeout is not None:
        config["start_to_close_timeout"] = start_to_close_timeout
    return config


@workflow.defn
class RoboticLabWorkflow:
    """Drive a sample through RobotA, Well Plate Dispenser, RobotA, Opentrons Flex."""

    @workflow.run
    async def run(self, sample: str) -> list[str]:
        # Workflow-side proxies; MCP clients and transports live on the Worker.
        robot_a = _mcp(ROBOT_A, start_to_close_timeout=ROBOT_A_START_TO_CLOSE)
        well_plate_dispenser = _mcp(WELL_PLATE_DISPENSER)
        opentrons_flex = _mcp(OPENTRONS_FLEX)

        steps: list[str] = []

        # 1. RobotA (takes a `prompt`; random 1-2 min to execute)
        steps.append(await _call_tool(robot_a, "move_to", {"prompt": f"Move sample {sample} to {WELL_PLATE_DISPENSER}"}))
        # 2. Well Plate Dispenser
        steps.append(await _call_tool(well_plate_dispenser, "measure", {"sample": sample}))
        # 3. RobotA (takes a `prompt`; random 1-2 min to execute)
        steps.append(await _call_tool(robot_a, "move_to", {"prompt": f"Move sample {sample} to {OPENTRONS_FLEX}"}))
        # 4. Opentrons Flex
        steps.append(await _call_tool(opentrons_flex, "measure", {"sample": sample}))

        return steps


def _mcp(name: str, *, start_to_close_timeout: timedelta | None = None) -> TemporalMCPClient:
    return TemporalMCPClient(name, activity_config=_activity_config(start_to_close_timeout=start_to_close_timeout))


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
            last_error = _format_error(exc)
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


# Natural-language prompt sent to IssacRobot.start_task.
ISSAC_ROBOT_PROMPT = "Move sample to Instrument1"


@workflow.defn
class IssacRobotWorkflow:
    """Make a new robotics task on the remote `IssacRobot` MCP service.

    Calls `start_task(prompt="Move sample to Instrument1")`. `start_task` returns
    immediately with `status='queued'` + a `task_id`; the robot task runs
    asynchronously (poll `get_task_status` separately if completion is needed).
    """

    @workflow.run
    async def run(self) -> str:
        issac_robot = _mcp(ISSAC_ROBOT)
        # NOTE: `start_task` has side effects on a physical robot and is not known
        # to be idempotent; `_call_tool` retries any failure up to MAX_RETRIES
        # times, which can queue duplicate tasks. See README safety notes.
        return await _call_tool(
            issac_robot,
            "start_task",
            {"prompt": ISSAC_ROBOT_PROMPT},
        )


def _format_error(exc: BaseException) -> str:
    """Render an exception tree, unwrapping temporalio + `ExceptionGroup` layers.

    `mcp.call_tool` raises `ActivityError` (str()=="Activity task failed"); the real
    reason is `exc.cause`, which temporalio may itself be an `ApplicationError`
    wrapping an anyio `ExceptionGroup` (`.exceptions`) holding the real transport
    error (e.g. `httpcore2.ReadError`/`httpx`/`MCPProtocolError`). `ActivityError`
    has `activity_type`/`retry_state`; `ApplicationError` has `type`/`non_retryable`/
    `details`.
    """
    parts: list[str] = []
    _walk_exception(exc, parts, seen=0)
    return " | ".join(parts)


def _walk_exception(exc: BaseException, parts: list[str], *, seen: int) -> None:
    if seen > 16 or exc is None:
        return
    parts.append(f"{type(exc).__module__}.{type(exc).__name__}: {exc}")
    activity_type = getattr(exc, "activity_type", None)
    if activity_type:
        parts.append(f"activity={activity_type}")
    retry_state = getattr(exc, "retry_state", None)
    if retry_state is not None:
        parts.append(f"retry_state={getattr(retry_state, 'name', retry_state)}")
    err_type = getattr(exc, "type", None)
    if err_type:
        parts.append(f"error_type={err_type}")
    non_retryable = getattr(exc, "non_retryable", None)
    if non_retryable is not None:
        parts.append(f"non_retryable={non_retryable}")

    children: list[BaseException] = []
    cause = getattr(exc, "cause", None) or getattr(exc, "__cause__", None)
    if isinstance(cause, BaseException):
        children.append(cause)
    # anyio/ExceptionGroup holds the real sub-exception(s):
    for sub in getattr(exc, "exceptions", None) or ():
        if isinstance(sub, BaseException):
            children.append(sub)
    # temporalio ApplicationError.details may carry nested error info:
    for detail in getattr(exc, "details", None) or ():
        if isinstance(detail, BaseException):
            children.append(detail)

    for child in children:
        _walk_exception(child, parts, seen=seen + 1)


@workflow.defn
class IssacRobotListToolsWorkflow:
    """Simplest `IssacRobot` test: MCP `tools/list` (read-only).

    Calls `TemporalMCPClient("IssacRobot").list_tools()`, which schedules
    `temporalio.mcp.IssacRobot.list-tools`. No `is_error` path and no side
    effects; if `list_tools` can't reach `POST /mcp`, the activity fails at the
    transport layer. Returns sorted tool names.

    Retry: uses **native** `RetryPolicy(maximum_attempts=MAX_ATTEMPTS)` (1 + 5
    retries, `retry_state=MAXIMUM_ATTEMPTS_REACHED`) rather than my `_mcp`
    pinned `maximum_attempts=1` + `_call_tool`, since `list_tools` isn't routed
    through `_call_tool`. (Result is `ListToolsResult`, cached per client.)
    """

    @workflow.run
    async def run(self) -> list[str]:
        issac_robot = TemporalMCPClient(
            ISSAC_ROBOT,
            activity_config={"retry_policy": RetryPolicy(maximum_attempts=MAX_ATTEMPTS)},
        )
        tools = await issac_robot.list_tools()
        return sorted(tool.name for tool in tools.tools)

@workflow.defn
class IssacRobotListTasksWorkflow:
    """Simple workflow: call `list_tasks` on the remote `IssacRobot` MCP service."""

    @workflow.run
    async def run(self) -> str:
        issac_robot = _mcp(ISSAC_ROBOT)
        return await _call_tool(issac_robot, "list_tasks", {})
