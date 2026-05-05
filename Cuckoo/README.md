# Cuckoo — GetTaskStatus

## Overview

Cuckoo Sandbox is an open-source automated malware analysis system. It executes suspicious files and URLs in an isolated virtual machine and produces a detailed behavioral report covering network traffic, file system changes, memory activity, and more.

**GetTaskStatus** checks the current state of a task that was previously submitted to Cuckoo by either the **Detonate File** or **Detonate URL** actions. Both of those actions are asynchronous — they submit the sample and return a `task_id` immediately, without waiting for analysis to complete. GetTaskStatus is the missing link between submission and report retrieval: it tells the playbook whether the task is still running, has finished successfully, or has failed, so the playbook knows when it is safe to call **Get Report**.

---

## The Problem This Solves

If a playbook called **Get Report** immediately after **Detonate File** or **Detonate URL**, it would fail silently. Cuckoo would have no report to return because analysis had not finished yet. There is no built-in blocking mechanism in the Cuckoo API — the caller is responsible for polling.

GetTaskStatus solves this by giving the playbook a reliable polling step. The playbook calls this action in a loop, checking the task status on each iteration. When the status reaches a terminal value (`reported` or `failed`), the loop exits and the playbook branches to the appropriate next step. Until then, the playbook waits and tries again.

---

## Where It Fits In the Playbook

```
┌─────────────────────────────────┐
│   Detonate File / Detonate URL  │
│   (returns task_id immediately) │
└────────────────┬────────────────┘
                 │
                 ▼
┌─────────────────────────────────┐
│         Get Task Status         │
│     (input: task_id)            │
└────────────────┬────────────────┘
                 │
        ┌────────┴────────┐
        │                 │
        ▼                 ▼
   "reported"          "failed"
        │                 │
        ▼                 ▼
┌──────────────┐  ┌──────────────────────┐
│  Get Report  │  │     Alert Analyst    │
│              │  │  (Jira / Teams)      │
└──────────────┘  └──────────────────────┘

        │
        │ (any other status)
        │
        ▼
┌─────────────────────────────────┐
│  "pending" / "running"          │
│  "completed"                    │
│                                 │
│  Wait 60 seconds, loop back     │
│  to Get Task Status             │
└────────────────┬────────────────┘
                 │
                 └──────────────────▶ Get Task Status
```

---

## Task Statuses

| Status      | Meaning                                                                 | Playbook Behaviour                          |
|-------------|-------------------------------------------------------------------------|---------------------------------------------|
| `pending`   | Task has been queued but no analysis machine has picked it up yet.      | Wait and loop back.                         |
| `running`   | An analysis VM is actively executing the sample.                        | Wait and loop back.                         |
| `completed` | Execution has finished and Cuckoo is generating the report.             | Wait and loop back.                         |
| `reported`  | The full report is available. Analysis completed successfully.          | Exit loop. Proceed to **Get Report**.       |
| `failed`    | Analysis failed. Errors are present in the task record.                 | Exit loop. Proceed to **Alert Analyst**.    |

---

## Integration Parameters

These values are configured once on the Chronicle SOAR integration settings page and apply to all actions in the Cuckoo integration.

| Parameter    | Type    | Mandatory | Description                                                                                          |
|--------------|---------|-----------|------------------------------------------------------------------------------------------------------|
| `Api Root`   | String  | Yes       | Base URL of the Cuckoo instance, e.g. `http://192.168.1.10:8090`. No trailing slash.                |
| `API Token`  | String  | No        | Bearer token for Cuckoo API authentication. Leave blank if the instance runs without authentication. |
| `Verify SSL` | Boolean | No        | Whether to verify TLS certificates on outbound requests. Defaults to `false`. Enable in production. |

---

## Action Parameters

| Parameter | Type    | Mandatory | Description                                                                                                      |
|-----------|---------|-----------|------------------------------------------------------------------------------------------------------------------|
| `task_id` | String  | Yes       | The numeric task identifier returned by **Detonate File** or **Detonate URL**. Must be a positive integer value. |

The `task_id` is validated before use. The action rejects empty values, non-numeric strings, and values less than or equal to zero.

---

## Action Output

The action produces three outputs.

**Script Result** — the raw status string (e.g. `reported`, `failed`, `pending`). This is the value the playbook branches on. Chronicle SOAR evaluates this string against the conditions configured on each outgoing branch of the action block.

**Human Readable Message** — a plain-language summary written to the SOAR case timeline so analysts can follow progress without inspecting raw data.

**JSON Result** — the full task detail object written to the case. Example:

```json
{
    "task_id": "889621",
    "status": "reported",
    "category": "file",
    "target": "malware_sample.exe",
    "machine": "win7x64",
    "added_on": "2024-01-16 12:00:00",
    "started_on": "2024-01-16 12:03:16",
    "completed_on": "2024-01-16 12:28:55",
    "duration_minutes": 25,
    "errors": [],
    "human_readable": "✅ Task 889621 is ready — analysis of malware_sample.exe completed in 25 minutes on win7x64. Proceed to Get Report."
}
```

---

## Error Handling

**Error override logic.** If the `errors` field returned by Cuckoo is non-empty, the action forces `status` to `failed` regardless of what Cuckoo reported in the `status` field. This is intentional: Cuckoo sometimes returns `status: completed` alongside a non-empty errors list when a task partially succeeded before crashing. Relying solely on the status field in that case would cause the playbook to call Get Report on a broken task. The override ensures the playbook always routes to the failure branch when errors are present.

**Task ID validation.** The `task_id` parameter is validated before it is interpolated into the Cuckoo API URL. The action rejects any value that is empty, contains non-digit characters, or is not greater than zero. This prevents path traversal and injection attacks against the Cuckoo API endpoint.

---

## Security Notes

- **API token is never logged.** The `API Token` parameter is extracted with `print_value=False`. It will not appear in SOAR execution logs or audit trails under any circumstances.
- **SSL verification should be enabled in production.** The `Verify SSL` parameter defaults to `false` for compatibility with self-signed certificates in lab environments. Set it to `true` for any deployment that communicates over a real network.
- **MOCK_MODE must be disabled before deployment.** `api_client.py` contains a `MOCK_MODE` flag that is set to `True` by default. In this mode the action returns hardcoded fixture data and makes no real HTTP requests. This flag **must be set to `False`** before the integration is deployed to a production Chronicle SOAR instance.

---

## Developer Notes

The integration follows a strict four-file architecture. Each file has a single responsibility.

| File                    | Responsibility                                                                                     |
|-------------------------|----------------------------------------------------------------------------------------------------|
| `core/auth.py`          | Reads credentials from the SOAR integration configuration and returns them as a typed dataclass.   |
| `core/api/api_client.py`| Handles all HTTP communication with the Cuckoo REST API. No business logic.                        |
| `core/manager.py`       | Contains all business logic. Transforms raw API responses into normalised, actionable data.        |
| `actions/GetTaskStatus.py` | Chronicle SOAR entry point. Reads playbook parameters, calls the manager, returns results to SOAR. |

For local development without a real Cuckoo instance, set `MOCK_MODE = True` in `api_client.py` (it is `True` by default). The client will return a realistic hardcoded response so the full action and manager logic can be exercised end-to-end. Set `MOCK_MODE = False` before deploying.
