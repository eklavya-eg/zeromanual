# Eye Workers

Celery workers that execute long-running application automation while Eye records task state and buffered step logs in the shared PostgreSQL database.

## Architecture

```mermaid
flowchart LR
    Producer[Eye/API or producer] -->|JSON task| Redis[(Redis broker DB 1)]
    Redis --> Celery[Celery job-application worker]
    Celery --> Start[(WorkerTaskRun: running)]
    Celery --> Claim{Claim domain/path primary key}
    Claim -->|Already seen| Duplicate[Skip duplicate before browser/LLM]
    Claim -->|New job| Static[Shared profile YAML + category PDF]
    Static --> Fetch[Browser Agent: read job description]
    Fetch -->|description + retained browser session| LLM[Structured red-flag eligibility check]
    LLM -->|red flag| Drop[Skip without applying]
    Duplicate --> Skips[(WorkerSkip: duplicate / redflag)]
    Drop --> Skips
    LLM -->|eligible| Browser[Browser Agent: apply selected PDF in same session]
    Browser --> Job[Job application website]
    Celery -->|flush on success/failure| Logs[(WorkerLog + final WorkerTaskRun)]
    Start --> EyeDB[(Shared Eye PostgreSQL)]
    Logs --> EyeDB
```

## Processing flow

Worker implementation classes live in the [`workers/handlers/`](workers/handlers/) package, separate from Celery task entrypoints in [`workers/tasks.py`](workers/tasks.py). Add future worker implementations to this package.

[`JobApplicationWorker`](workers/handlers/job_application.py) keeps each step independently testable:

1. `load_profile` reads the candidate's shared `../static/profile.yaml` and validates its redflags.
2. `select_resume` selects an existing PDF from `../static/resume_pdf/` using `resume_category`. Missing or null categories use the general resume; invalid categories fail payload validation. A missing PDF stops processing before any browser work. No resume JSON is read, tailored, rendered, copied, or overwritten, regardless of score.
3. `build_browser_task` loads the platform's application prompt and appends job metadata, the profile, category, absolute PDF path, and a per-execution resume UUID. Both prompt files are checked before session allocation.
4. `fetch_job_description` uses the platform's description prompt in a new browser-session UUID, verifies the title/company, and returns the full description without applying. Invalid descriptions stop the pipeline.
5. `check_eligibility` evaluates profile redflags with one structured LLM call returning only `is_redflag` and `reason`. It never tailors a resume. Red-flag jobs return `status=skipped` before application. Profiles without redflags need no LLM call. This check applies at every score.
6. `invoke_browser_agent` applies using the same session and explicitly authorizes only the selected PDF through `available_file_paths`; the description instruction authorizes no uploads. The browser uploads the PDF when a separate resume is required or a different-resume option is offered. Queued instructions are polled through `GET /instructions/{task_id}` with a 600-second limit.
7. Results retain `browser_session_id`, `resume_id`, and `resume_path`. The resume UUID identifies this execution's selection, not a newly generated file; concurrent executions can safely select the same existing PDF.
8. A `finally` block calls `DELETE /sessions/{browser_session_id}` after success, red-flag skip, or failure after session allocation. Failures before session allocation do not trigger cleanup.

### Resume categories and shared paths

| `resume_category` | File in repository `static/resume_pdf/` |
| --- | --- |
| `general resume` (also missing/null) | `general_resume.pdf` |
| `software engineer` | `software_engineer.pdf` |
| `ai engineer` | `ai_engineer.pdf` |
| `devops engineer` | `devops_engineer.pdf` |
| `backend engineer` | `backend_engineer.pdf` |

`PROFILE_DATA_PATH` defaults to `static/profile.yaml`; `RESUME_PDF_DIR` defaults to `static/resume_pdf`. Relative environment paths resolve from the repository root, independent of the process working directory. Absolute paths are also supported. The old `RESUME_DATA_PATH` and `WORKER_OUTPUT_DIR` settings are no longer used. Existing `PROFILE_DATA_PATH=static/profile.yaml` configurations now resolve to the shared profile.

Task-level `profile_path` and `resume_path` overrides remain available; `resume_path` must identify an existing PDF and takes precedence over the category. Relative task overrides resolve from the process working directory; prefer absolute paths.

### Platform prompts

All platforms use the same Celery task, queue, and `JobApplicationWorker`. Browser instructions live in [`workers/prompts/job_application/`](workers/prompts/job_application/). Each platform directory contains `fetch_job_description.txt` and `apply.txt`. `platform: "Naukri"` loads `naukri/`; unknown or missing platforms use `default/`.

To add custom instructions, copy both files from `default/` into a new platform directory and edit them. Directory names use lowercase platform names, replacing spaces and hyphens with underscores (for example, `Example Jobs` loads `example_jobs/`). Matching ignores case and surrounding whitespace. Known directories with a missing or empty prompt fail before opening a browser. Prompt files contain instructions only; the worker appends task-specific metadata, profile, and resume details. No new worker, queue, or Python registry entry is needed.

The browser service implements browser lifecycle management and its TTL; the worker requests explicit termination when finished. DELETE transport failures are retried using the task's retry policy because deletion is idempotent. Cleanup errors are recorded as `close_browser_session` warnings without replacing the application result or masking its original failure; service TTL cleanup remains a fallback when deletion cannot be completed. A retained `browser_session_id` is an audit identifier, not a promise that the browser or its instruction records still exist.

Both services must be able to access the absolute resume path (use a shared volume when running separately). Resume artifacts remain available after completion for traceability; browser termination does not delete them.

Network-only steps use the argument-based `RetryPolicy`. `strategy` can be `fixed` or `exponential`, and callers choose attempt count and delay bounds. Browser POSTs retry only connection-establishment/pool failures: an ambiguous read/write failure is terminal because resending could apply twice. Instruction polling can safely retry transport failures. Static loading and schema validation are not blindly retried.

## Job identity, duplicate prevention, and skips

Before constructing the worker or starting any browser/LLM work, the Celery entrypoint canonicalizes the job URL and atomically inserts it into `job_applications`:

```text
https://www.naukri.com/job-listings-123?source=recommendations#apply
http://www.naukri.com/job-listings-123?tracking=another
→ www.naukri.com/job-listings-123
```

`job_applications.job_url` is the **primary key**. It contains only lowercase domain (and nondefault port if present) plus the case-sensitive URL path. Scheme, `?query`, and `#fragment` are removed. The original URL remains in memory for browser navigation, while the persisted `WorkerTaskRun.job_url` and its payload URL use the canonical key. `www` is not silently merged with a different hostname; path casing and trailing slash are preserved. Query-only job identifiers will intentionally collapse to the same identity under this rule, so use path-specific listing URLs.

A unique database insert—not a check-then-insert—ensures two simultaneous workers cannot both claim a URL. If it already exists in **any state**, processing immediately returns `status=skipped`, `skip_reason=duplicate`, without opening a browser or making an LLM call. Failed/red-flag/running entries remain blocked too, because an ambiguous application response must not cause a second submission. An intentional retry requires an operator to review/reset that identity; there is no automatic replay. The ledger prevents repeat processing, not a guarantee that a website accepted an application.

Task runs retain their UUID primary keys to preserve every duplicate attempt separately. `worker_skips` stores one record per skipped run with canonical URL, `reason` (`duplicate` or `redflag`), details, and timestamp. A skipped run sets **both `success=false` and `failed=false`**. Logs, run state, skip record, and the claiming job's outcome flush in one transaction; duplicate attempts never overwrite the original job's outcome. Eye's Workers dashboard shows a Skipped metric/status filter and per-task skip reasons; `GET /api/workers/runs/{task_run_id}/skip` exposes the skip record.

Existing task URLs are canonicalized and previously seen jobs are backfilled into the ledger by the migration. Regenerate **both** Eye's and workers' Prisma clients after applying it, then restart those services. Candidate redflags are read from the shared repository `static/profile.yaml` by default.

## Observability behavior

- At task start, the worker upserts its `Worker` registration and immediately inserts a `WorkerTaskRun` with `started=true` and `status=running`.
- Step logs stay in an in-memory buffer during processing.
- On success, skip, or terminal failure, the complete buffer is inserted into `WorkerLog` and the run is finalized with `success`, `failed`, `step_failed`, `error`, and result fields.
- A normalized log table is used instead of dynamically creating one table per worker. Every log is still directly related to both its worker and task run, which keeps Prisma queries and database migrations stable.

The schema and migration live in `../eye/prisma`; workers generate their Prisma client from that source of truth and use the same `DATABASE_URL`.

## Payload

```json
{
  "job_url": "https://company.example/jobs/backend-engineer",
  "job_title": "Backend Engineer",
  "company_name": "Example Company",
  "package": "INR 12–18 LPA",
  "platform": "Naukri",
  "resume_category": "backend engineer",
  "max_browser_steps": 100,
  "retry": {
    "strategy": "exponential",
    "max_attempts": 3,
    "initial_delay_seconds": 2,
    "max_delay_seconds": 30
  }
}
```

Only `job_url`, `job_title`, and `company_name` are required. `package` (observed INR pay, preserving ranges/periods) and `platform` are accepted and persisted; omitted, null, blank, or undisclosed values become `"NA"` for compatibility with old queued messages. The Naukri crawler sends `platform: "Naukri"` and includes `resume_category` in Redis messages. Numeric crawler values for `package` and `experience` are accepted and normalized to strings, including zero.

Company name, job title, canonical job URL, INR package, and platform are saved as explicit columns in both `WorkerTaskRun` and the first-claim `JobApplication` ledger, as well as the task's JSON payload. Each duplicate attempt retains its own metadata without replacing the original claiming job's metadata. Eye's worker history and task details expose all five fields.

The `20261107174500_job_metadata` migration adds the columns without deleting history and backfills existing company/title/pay from payloads. Historical Naukri URLs identify the platform when it was not recorded; unavailable pay remains `"NA"`. Apply Eye's migrations and regenerate both Prisma clients before restarting Eye and the Celery worker.

The description is fetched from the job website, not supplied through Redis. `resume_category` is optional and accepts only the five values listed above.

## Setup

```powershell
Copy-Item .env.example .env
uv sync
uv run prisma generate --schema ..\eye\prisma\schema.prisma
```

Configure the real LLM key in `.env` for the red-flag eligibility check. Browser installation and browser configuration belong to the Browser Agent service; the worker uploads an existing PDF and does not run a local resume renderer.

## Run the worker

Workers register in Eye's `workers` table when Celery becomes ready, **before any task is received**. Task processing also upserts the same registration as a fallback. Repeated starts reuse the worker's name/ID instead of creating duplicates. Eye and workers must use the same `DATABASE_URL`.

To register the configured worker without starting a consumer or processing any queued applications:

```powershell
uv run python -m workers.registration
```

This adds the worker to the dashboard with zero runs; it does not claim the process is online. The Enabled badge is configuration/registration, not a live Celery heartbeat. Database registration errors are logged by Celery; fix database connectivity and restart or rerun the registration command.

Celery's Windows-safe local pool:

```powershell
uv run celery -A workers.celery_app:celery_app worker --loglevel=INFO --pool=solo -Q job-applications
```

## Enqueue a task

```powershell
@'
from workers.tasks import apply_to_job

result = apply_to_job.delay({
    "job_url": "https://company.example/jobs/backend-engineer",
    "job_title": "Backend Engineer",
    "company_name": "Example Company",
    "retry": {
        "strategy": "exponential",
        "max_attempts": 3,
        "initial_delay_seconds": 2,
        "max_delay_seconds": 30,
    },
})
print(result.id)
'@ | uv run python -
```

The task payload is serialized onto Redis by Celery. Broker DB `1` and result DB `2` are intentionally separate from Eye's notification Redis DB `0`.

## Validate

```powershell
uv run pytest -q
$env:RUN_DATABASE_TESTS = "1"
uv run pytest -q
```
