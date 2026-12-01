"""Start an IssacSimRobotWorkflow on the same task queue as run_worker.py."""

import asyncio

from temporalio.client import Client

from run_worker import TASK_QUEUE
from workflows import IssacSimRobotWorkflow


async def main() -> None:
    client = await Client.connect("localhost:7233")
    result = await client.execute_workflow(
        IssacSimRobotWorkflow.run,
        id="issacsimrobot-move-sample-workflow",
        task_queue=TASK_QUEUE,
    )
    print(result)


if __name__ == "__main__":
    asyncio.run(main())
