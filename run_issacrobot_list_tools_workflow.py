"""Start an IssacRobotListToolsWorkflow (MCP `tools/list` test) on the run_worker.py task queue."""

import asyncio

from temporalio.client import Client

from run_worker import TASK_QUEUE
from workflows import IssacRobotListToolsWorkflow


async def main() -> None:
    client = await Client.connect("localhost:7233")
    result = await client.execute_workflow(
        IssacRobotListToolsWorkflow.run,
        id="issacrobot-list-tools-workflow",
        task_queue=TASK_QUEUE,
    )
    print(result)


if __name__ == "__main__":
    asyncio.run(main())
