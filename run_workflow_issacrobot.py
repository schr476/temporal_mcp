"""Copy of run_workflow.py, but starts `IssacRobotWorkflow` (IssacRobot) instead of `RoboticLabWorkflow` (RobotA).

Same task queue as run_worker.py. `IssacRobotWorkflow` uses the remote `IssacRobot`
MCP service (`start_task(prompt="Move sample to Instrument1")`) instead of `RobotA`,
and returns a string (not a list of steps), so we print it directly.
"""

import asyncio

from temporalio.client import Client

from run_worker import TASK_QUEUE
from workflows import IssacRobotWorkflow


async def main() -> None:
    client = await Client.connect("localhost:7233")
    result = await client.execute_workflow(
        IssacRobotWorkflow.run,
        # NOTE: IssacRobotWorkflow.run takes no `sample` argument (unlike RoboticLabWorkflow).
        id="issacrobot-move-sample-workflow",
        task_queue=TASK_QUEUE,
    )
    print(result)


if __name__ == "__main__":
    asyncio.run(main())
