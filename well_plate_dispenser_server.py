"""MCP server for the instrument service named "Well Plate Dispenser".

Run standalone over stdio (the Worker normally launches this as a subprocess):

    uv run well_plate_dispenser_server.py

Fault injection: the `measure` tool FAILS ~50% of the time (random per call)
with a `ToolError`, which the caller receives as a tool result with
`is_error=True`. Failure is simulated server-side; results are still recorded
in Temporal Event History, and an `is_error` result is NOT retried at the
Activity level (see temporalio-mcp docs).
"""

import random

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

server = MCPServer("Well Plate Dispenser")

# Probability that `measure` fails on any given call.
FAILURE_RATE = 0.5

_FAILURE_MESSAGE = "Well Plate Dispenser simulated failure (50% random fault)"


@server.tool()
def measure(sample: str) -> str:
    """Acquire a measurement of a sample on Well Plate Dispenser.

    Simulated fault injection: fails ~50% of the time with a tool error.
    """
    if random.random() < FAILURE_RATE:
        raise ToolError(_FAILURE_MESSAGE)
    return f"Well Plate Dispenser measured {sample}"


if __name__ == "__main__":
    server.run()
