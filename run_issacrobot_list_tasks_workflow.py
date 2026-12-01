"""Start an IssacRobotListTasksWorkflow on the same task queue as run_worker.py."""

import asyncio

from temporalio.client import Client

from run_worker import TASK_QUEUE
from workflows import IssacRobotListTasksWorkflow


async def main() -> None:
    client = await Client.connect("localhost:7233")
    result = await client.execute_workflow(
        IssacRobotListTasksWorkflow.run,
        id="issacrobot-list-tasks-workflow",
        task_queue=TASK_QUEUE,
    )
    print(result)


if __name__ == "__main__":
    asyncio.run(main())
