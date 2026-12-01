# Temporal + MCP example: RobotA, Instrument1, Instrument2

A minimal example built on Temporal's standalone **Model Context Protocol (MCP)** integration
(`temporalio-mcp`, `temporalio.mcp`), following
<https://docs.temporal.io/develop/python/integrations/mcp>.

It defines **three MCP services**:

| Service name | MCP server file | Tool |
| --- | --- | --- |
| `RobotA` | `robot_a_server.py` | `move_to(prompt: str) -> str` — takes a natural-language `prompt`, **random 1-2 min** to execute |
| `Instrument1` | `instrument1_server.py` | `measure(sample: str) -> str` — **fails ~50% of the time** (see Fault injection) |
| `Instrument2` | `instrument2_server.py` | `measure(sample: str) -> str` |
| `IssacSimRobot` | remote HTTP MCP at `http://130.20.213.213:9001/mcp` | see [IssacSimRobot](#issacsimrobot-remote-mcp-service) |

Each server is a small [MCP Python SDK v2](https://github.com/modelcontextprotocol/python-sdk)
`MCPServer` spoken to over **stdio**; the Temporal Worker starts each as a subprocess and
registers it under its service name with `MCPPlugin`. Every MCP operation inside a Workflow
becomes a Temporal Activity (`temporalio.mcp.<name>.<operation>`), so results are recorded in
Event History, retried, and replay-safe. Keep any state needed across calls in the Workflow or
in the MCP server's own persistent storage — a Worker restart creates a fresh MCP connection.

## Workflow

`workflows.py` defines `RoboticLabWorkflow`, which calls the services **in this exact order**:

1. **`RobotA`** — `move_to(prompt="Move sample <sample> to Instrument1")` *(random 1-2 min)*
2. **`Instrument1`** — `measure(sample=...)`
3. **`RobotA`** — `move_to(prompt="Move sample <sample> to Instrument2")` *(random 1-2 min)*
4. **`Instrument2`** — `measure(sample=...)`

Workflow-side code only constructs `TemporalMCPClient("<name>")` proxies; all MCP
clients, transports, and credentials live on the Worker. A tool result with `is_error=True`
completes the Activity successfully, so the Workflow inspects it and raises `ApplicationError`
(non-retryable); JSON-RPC protocol errors fail the Activity with `MCPProtocolError`.

The workflow returns the text content of each call, one string per step, in call order.

## Run it

Python 3.11+ is required (this project pins 3.12 via `.python-version`).

```bash
# 1. Install dependencies
uv sync

# 2. Start a Temporal Development Server at localhost:7233
temporal server start-dev        # or: npx @temporalio/cli server start-dev

# 3. In one terminal, start the Worker (launches the three MCP servers as subprocesses)
uv run run_worker.py

# 4. In another terminal, start the workflow
uv run run_workflow.py
```

Expected output of step 4 (steps appear in `RobotA, Instrument1, RobotA, Instrument2` order):

```
1. RobotA executed prompt 'Move sample sample-001 to Instrument1' in 73.2s
2. Instrument1 measured sample-001
3. RobotA executed prompt 'Move sample sample-001 to Instrument2' in 104.7s
4. Instrument2 measured sample-001
```

## IssacSimRobot: remote MCP service

A fourth MCP client, **`IssacSimRobot`**, is registered in `run_worker.py`:

```python
"IssacSimRobot": lambda: MCPClient("http://130.20.213.213:9001/mcp"),
```

- **Naming:** registered key is **`IssacSimRobot`** (exact, case-sensitive; 'Sim' added per
  latest instruction). The previous name `IssacRobot` is kept as a back-compat alias to the same
  URL. (Separate from the local `RobotA` stdio service.) The remote server's own name is
  irrelevant to temporalio-mcp; what matters is that `TemporalMCPClient` and `MCPPlugin` keys match.
- **Use it from a Workflow with
  `TemporalMCPClient("IssacSimRobot")` (e.g. `_mcp("IssacSimRobot", ...)`). The name must match this
  `MCPPlugin` key. Not a local stdio subprocess; no `StdioServerParameters`. Server reports
  itself as **"ARCADIA Robotics Agent API" v2.0.0, "RESTful API with MCP support",
  `mcp_endpoint="/mcp"`**.
- **Transport:** Streamable HTTP at `http://130.20.213.213:9001/mcp` (bare URL selects
  Streamable HTTP). The same app also serves REST (`POST /api/v1/tasks/start`, etc.) and
  `GET /openapi.json`, but the requirement is the MCP endpoint. Resolve any credentials inside
  this Worker-side factory, never in Workflow code/Event History; connections open lazily.
- **API (`start_task`):** `@app.post("/api/v1/tasks/start", operation_id="start_task",
  response_model=StartTaskResponse, status_code=200)`. FastAPI-style MCP exposes it as MCP tool
  **`start_task`** (operation id). Call `await issac_robot.call_tool("start_task", {...})`.
  - `StartTaskRequest`: **`prompt: str` (required, min length 1)** — natural-language robotics
    task, e.g. `"Transfer the gray cube to the centrifuge"`; optional `model_id: str|null`
    (AWS Bedrock model id), `temperature: float|null` (0.0-1.0, default 0.0), `verbose: bool`
    (default false), `skill_stats_mode: bool` (default false), `category: str|null`,
    `log_tag: str|null`.
  - `StartTaskResponse`: `task_id: str` (UUID), `status: "queued"`, `message: str`,
    `queue_position: int|null`. **`start_task` returns immediately; the robot task runs
    asynchronously.** To wait for completion, poll `GET /api/v1/tasks/{task_id}/status`
    (`operation_id="get_task_status"`, `task_id` path param; status `queued`/`in_progress`/
    `complete`/`failed`, `result`, `progress`, timestamps) — or the corresponding MCP tool —
    and/or `list_tasks`, `health_check`. Also raises if AWS credentials aren't configured
    (unless dry-run).
- **Workflow order is unchanged.** `RoboticLabWorkflow` still calls
  `RobotA -> Instrument1 -> RobotA -> Instrument2`. Registering `IssacSimRobot` does not add a
  workflow step. Example:
  ```python
  issac = TemporalMCPClient("IssacSimRobot")  # or _mcp("IssacSimRobot", start_to_close_timeout=...)
  await issac.call_tool("start_task", {"prompt": "Transfer the gray cube to the centrifuge"})
  ```
  `issac.call_tool(...)` directly has **no** retry; wrap with `_call_tool(issac, "start_task",
  {...})` to get the **5x retry** — see safety below.
- **Safety / retry tension:** `start_task` has **side effects on a physical robot** and is
  **not known to be idempotent**, yet temporalio-mcp retries retryable failures and my
  `_call_tool` retries **any** failure up to 5 times. Retrying `start_task` can **queue
  duplicate robot tasks**. Confirm idempotency, or use `RetryPolicy(maximum_attempts=1)` /
  don't route `start_task` through `_call_tool`, and gate motion. temporalio-mcp requires
  **idempotent** side-effecting tools. Because `start_task` is async (returns `queued`), a
  transport timeout can still mean the task was queued server-side.
- **Connectivity note:** REST `GET /openapi.json`, `GET /`, `GET /health` respond, but in my
  environment `POST /mcp` (MCP `initialize`) was **connection-reset** while REST worked; verify
  `list_tools()` returns `start_task` from your worker's network/auth before relying on it.

## RobotA: takes a `prompt`, random 1-2 minute execution

`RobotA.move_to(prompt: str)` accepts a natural-language **`prompt`** (here the workflow sends
`Move sample <sample> to Instrument1` / `... Instrument2`) and then **takes a random amount of
time between 1 and 2 minutes to execute** — `await asyncio.sleep(random.uniform(60, 120))`
(seconds; fresh roll per call, inside the tool/Activity, so Workflow replay is unaffected). The
workflow calls RobotA twice, so a run takes ~2-4 minutes plus retries.

**Timeout interaction:** temporalio-mcp's default per-operation **Start-To-Close timeout is 1
minute**, which would kill a 1-2 minute `RobotA` call. `RoboticLabWorkflow` therefore builds the
`RobotA` client with `activity_config={"start_to_close_timeout": timedelta(minutes=3), ...}` (3
min > 120 s max; `ROBOT_A_START_TO_CLOSE`). temporalio-mcp still **heartbeats** while the request
runs (10 s `heartbeat_timeout`, heartbeats at half that interval), so a slow `RobotA` isn't
mistaken for a lost worker. The `maximum_attempts=1` pin and workflow-level retry (see Retries)
are unchanged; `Instrument1`/`Instrument2` keep the default 1-minute timeout. If `RobotA` ever
exceeded its timeout, my workflow-level retry would retry it (and re-sleep a new random
duration).

## Fault injection: Instrument1 fails 50% of the time

`Instrument1.measure` is randomly unreliable. On ~50% of calls (`random.random() < FAILURE_RATE`,
`FAILURE_RATE = 0.5`, fresh roll per call) it raises `ToolError("Instrument1 simulated failure
(50% random fault)")`. Per MCP SDK v2 semantics this returns a tool result with `is_error=True`
(not a JSON-RPC protocol error); per temporalio-mcp, such a result **completes the Activity
successfully and is not retried** at the Activity level. `RoboticLabWorkflow` inspects `result.is_error`, **treats it as a failure, and retries** (see
Retries below), so the ~50% per-call fault is hidden from the caller on runs where a retry
succeeds; Instrument1 is still randomly failing ~50% of individual `call-tool` invocations in
Event History. A run only fails if *all* attempts for a step fail.

Change `FAILURE_RATE` in `instrument1_server.py` to tune, or drop the `random` check to make
Instrument1 reliable again.

## New workflow: `IssacSimRobotWorkflow`

`workflows.py` also defines **`IssacSimRobotWorkflow`** (`workflows.IssacSimRobotWorkflow`), a
separate workflow (the `RoboticLabWorkflow` order is untouched) that makes a robotics task on
the **`IssacSimRobot`** service with a natural-language prompt:

```python
@workflow.defn
class IssacSimRobotWorkflow:
    @workflow.run
    async def run(self) -> str:
        issac_sim_robot = _mcp(ISSAC_SIM_ROBOT)
        return await _call_tool(issac_sim_robot, "start_task", {"prompt": ISSAC_SIM_ROBOT_PROMPT})
```

- **Service:** `IssacSimRobot`; **tool:** `start_task`; **args:** `prompt` (required) — here
  **`"Move sample to Instrument1"`** (`ISSAC_SIM_ROBOT_PROMPT`). Optional `model_id`,
  `temperature`, `verbose`, `skill_stats_mode`, `category`, `log_tag` can be added.
- It schedules `temporalio.mcp.IssacSimRobot.call-tool` and returns the `StartTaskResponse`
  text (`task_id`, `status: "queued"`, `message`, `queue_position`). **Async:** `start_task`
  returns immediately; poll `get_task_status` for `complete`/`failed` if you need to wait
  (not done here; see IssacSimRobot notes).
- **Retry-5 applies** via `_call_tool`, but `start_task` is side-effecting and **not known to be
  idempotent** → risk of duplicate robot tasks on retry; see safety notes. Not wired into
  `RoboticLabWorkflow`.
- Run worker, then: `uv run run_issacsimrobot_workflow.py`. The client starts
  `IssacSimRobotWorkflow` (id `issacsimrobot-move-sample-workflow`, task queue `mcp-robotic-lab`).
- `IssacSimRobotWorkflow` is registered in `run_worker.py` alongside `RoboticLabWorkflow`.
- `run_issacsimrobot_workflow.py` — client for this workflow.

## Retries: any MCP server failure is retried at least 5 times

If **any** MCP service fails — `RobotA`, `Instrument1`, or `Instrument2`, on **any** step —
`_call_tool` in `workflows.py` retries, **at least 5 times** (`MAX_RETRIES = 5`,
`MAX_ATTEMPTS = MAX_RETRIES + 1 = 6` total attempts per call). Retryable failure kinds:

- **`is_error=True` tool results** (e.g. `Instrument1`'s 50% `ToolError`, or any server error
  reported in-band). Per temporalio-mcp these *complete* the Activity successfully and are **not**
  retried by Temporal's policy, so the workflow retries them explicitly. **Not** retried by
  default otherwise; see `temporalio-mcp` docs.
- **Raised activity/protocol failures** — `mcp.call_tool` raising `MCPProtocolError`
  (JSON-RPC error, invalid response, invalid args) or `ActivityError` (closed connection,
  transport exception, request timeout, internal server error, lost worker). Catching in the
  workflow retries these too.

Only after `MAX_ATTEMPTS` consecutive failures does `_call_tool` raise a **non-retryable
`ApplicationError`** (`... failed after N attempts (M retries): <last error>`), failing the
Workflow; nothing after the failing step runs. Retrying happens in Workflow code, which is
**replay-safe** (`workflow.logger.warning` on each retry; results/failures are recorded in Event
History; the randomness is server-side in the MCP tool, not in Workflow code).

**No nested retry layers:** temporalio-mcp's own Activity retry is pinned to
`activity_config={"retry_policy": RetryPolicy(maximum_attempts=1)}` per `TemporalMCPClient`, so
retry count is controlled solely by `MAX_RETRIES`. Change `MAX_RETRIES` in `workflows.py`;
protocol errors that are non-retryable at the Activity level (invalid request, invalid
arguments, invalid response schema) are still *retried* here per the requirement, but can't
succeed on retry — they'll exhaust `MAX_ATTEMPTS` and fail. There's no backoff between retries in
this minimal example; add `await workflow.sleep(...)` or a native `RetryPolicy` backoff if needed.

Open the workflow in the Web UI at <http://localhost:8233> to see the
Open the workflow in the Web UI at <http://localhost:8233> to see the
`temporalio.mcp.RobotA.call-tool`, `temporalio.mcp.Instrument1.call-tool`, and
`temporalio.mcp.Instrument2.call-tool` Activities in its Event History.

## Files

- `robot_a_server.py`, `instrument1_server.py`, `instrument2_server.py` — the three MCP services.
- `workflows.py` — `RoboticLabWorkflow`: `RobotA → Instrument1 → RobotA → Instrument2`.
- `run_worker.py` — Temporal Worker + `MCPPlugin` registering `RobotA`, `Instrument1`, `Instrument2`
  (stdio transports; `connection_idle_timeout`, `activity_config`, etc. can be configured here).
- `run_workflow.py` — client that starts `RoboticLabWorkflow` on task queue `mcp-robotic-lab`.

## Notes from the integration guide

- `TemporalMCPClient` also exposes `list_tools`, `list_prompts`, `get_prompt`, `list_resources`,
  `list_resource_templates`, and `read_resource`, each scheduled as its own Temporal Activity.
- Default per-operation Start-To-Close Timeout is 1 minute, with a 10-second Heartbeat timeout;
  tune per client via `activity_config`. Tools with side effects must be idempotent, since an
  Activity can run more than once.
- `list_tools()` is cached per Workflow-side client object (`cache_tools_list=False` to disable).
- Servers that speak Streamable HTTP can be registered instead of stdio, e.g.
  `"RobotA": lambda: MCPClient("http://localhost:8000/mcp")`.
