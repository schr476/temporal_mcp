"""MCP server for the robot service named "RobotA".

Run standalone over stdio (the Worker normally launches this as a subprocess):

    uv run robot_a_server.py

Behavior:
  * `move_to` takes a natural-language **`prompt`** (what the robot should do).
  * It then takes a RANDOM amount of time between **1 and 2 minutes** to execute
    (`random.uniform(60, 120)` seconds, fresh roll per call).
  * Because execution can take up to 2 minutes, callers must use a
    Start-To-Close timeout > 2 minutes (the workflow uses 3 minutes); temporalio-mcp
    sends heartbeats while the request runs, and a `start_to_close` timeout would
    otherwise cancel the activity. The randomness is server-side (Activity side),
    so Workflow replay is unaffected.
"""

import asyncio
import random

from mcp.server.mcpserver import MCPServer

server = MCPServer("RobotA")

# Random execution duration bounds, in seconds (1 minute .. 2 minutes).
MIN_EXECUTION_SECONDS = 60.0
MAX_EXECUTION_SECONDS = 120.0


@server.tool()
async def move_to(prompt: str) -> str:
    """Give RobotA a `prompt`; it executes for a random 1-2 minutes, then confirms."""
    duration = random.uniform(MIN_EXECUTION_SECONDS, MAX_EXECUTION_SECONDS)
    await asyncio.sleep(duration)
    return f"RobotA executed prompt {prompt!r} in {duration:.1f}s"


if __name__ == "__main__":
    server.run()
