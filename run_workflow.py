"""Start a RoboticLabWorkflow on the same task queue as run_worker.py."""

import asyncio

from temporalio.client import Client

from run_worker import TASK_QUEUE
from workflows import RoboticLabWorkflow


async def main() -> None:
    client = await Client.connect("localhost:7233")
    result = await client.execute_workflow(
        RoboticLabWorkflow.run,
        "sample-001",
        id="robotic-lab-workflow",
        task_queue=TASK_QUEUE,
    )
    for i, step in enumerate(result, start=1):
        print(f"{i}. {step}")


if __name__ == "__main__":
    asyncio.run(main())
