"""Start a Temporal Worker with MCP services RobotA, Instrument1, and Instrument2.

Each service is a separate stdio MCP server started by this Worker as a subprocess.
Requires a Temporal Dev Server at localhost:7233 (e.g. `temporal server start-dev`).
"""

import asyncio
import sys
from pathlib import Path

from mcp import Client as MCPClient, StdioServerParameters, stdio_client
from temporalio.client import Client
from temporalio.mcp import MCPPlugin
from temporalio.worker import Worker

from workflows import IssacSimRobotWorkflow, RoboticLabWorkflow

TASK_QUEUE = "mcp-robotic-lab"

HERE = Path(__file__).parent


def stdio_server(script: str) -> StdioServerParameters:
    """Launch an MCP server script from this directory with the current interpreter."""
    return StdioServerParameters(command=sys.executable, args=[str(HERE / script)])


async def main() -> None:
    # Service names registered here must match TemporalMCPClient names in workflows.py.
    plugin = MCPPlugin(
        clients={
            "RobotA": lambda: MCPClient(stdio_client(stdio_server("robot_a_server.py"))),
            "Instrument1": lambda: MCPClient(stdio_client(stdio_server("instrument1_server.py"))),
            "Instrument2": lambda: MCPClient(stdio_client(stdio_server("instrument2_server.py"))),
            # Remote MCP service over Streamable HTTP (not a local stdio subprocess).
            # API reference: https://gitlab.pnnl.gov/foundational-autonomy-investment/thrust-3-robotics/arcadia-robotics/arcadia_robotics_agent/-/blob/main/arcadia_robotics_api.py?ref_type=heads#L413
            "IssacSimRobot": lambda: MCPClient("http://130.20.213.213:9001/mcp"),
            # Back-compat alias (previous name), same server:
            "IssacRobot": lambda: MCPClient("http://130.20.213.213:9001/mcp"),
        },
    )

    client = await Client.connect("localhost:7233")

    async with Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[RoboticLabWorkflow, IssacSimRobotWorkflow],
        plugins=[plugin],
    ):
        print(f"Worker listening on task queue {TASK_QUEUE!r}...")
        await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
