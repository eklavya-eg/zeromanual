# Workers

[Repository map](../AGENTS.md) | [Setup and processing details](README.md)

## Purpose and worker types

This Python/Celery project owns long-running background workers. Worker types
belong in the [handlers package](workers/handlers/), separate from Celery task
entrypoints and shared infrastructure. Currently the concrete implementation is
[JobApplicationWorker](workers/handlers/job_application.py); do not assume
additional worker types already exist.

The producer scores, filters, and caps jobs before enqueueing them. The application
worker claims the job identity, loads the shared candidate profile, selects the
category PDF, and sends one platform-specific application instruction to Browser
Agent. It does not check eligibility, call an LLM, tailor resumes, or fetch a job
description separately. Duplicate jobs are skipped. The browser is closed when
processing finishes, while the existing PDF remains available.

## Code map

- [workers/celery_app.py](workers/celery_app.py): broker, queue routing, and
  startup registration; [workers/tasks.py](workers/tasks.py): `workers.apply_to_job`.
- [workers/handlers/job_application.py](workers/handlers/job_application.py):
  independently testable application processing steps.
- [workers/jobs.py](workers/jobs.py): canonical job identity and database claims.
- [workers/observability.py](workers/observability.py) and
  [workers/registration.py](workers/registration.py): run state, buffered logs,
  and worker registration in Eye's database.
- [workers/settings.py](workers/settings.py), [workers/schemas.py](workers/schemas.py),
  [workers/retry.py](workers/retry.py):
  configuration, payload/result contracts, and retry helpers.
- [../static](../static/): shared profile YAML and five category PDFs in
  [../static/resume_pdf](../static/resume_pdf/).
- [workers/prompts/job_application](workers/prompts/job_application/): platform
  prompt directories containing `apply.txt`; unregistered
  platforms use `default/`. [tests](tests/): worker behavior tests.

## Commands

Run from this directory with a private environment configured:

```powershell
uv sync
uv run prisma generate --schema ..\eye\prisma\schema.prisma
uv run pytest -q
```

Start a consumer only when processing queued applications is intended:

```powershell
uv run celery -A workers.celery_app:celery_app worker --loglevel=INFO --pool=solo -Q job-applications
```

The queue argument must match `WORKER_QUEUE` if changed. Runtime dependencies
include PostgreSQL, Redis, and Browser Agent. The worker needs no LLM credentials.
Both services must be able to access the selected absolute PDF path.

## Change boundaries

- Add new worker types under handlers and explicitly wire their task names,
  payloads, routing, registration, and observability. Reuse existing helpers.
- [Eye's schema](../eye/prisma/schema.prisma) is the database source of truth.
  Both services must share `DATABASE_URL` and regenerate clients after changes.
- Preserve atomic domain/path job claims before browser work. A failed
  or skipped claim is not automatically eligible for replay.
- Keep skipped runs distinct from success and failure. Logs are buffered during
  work and flushed with final state; registration is not a live heartbeat.
- Never invent candidate facts. Select an existing category PDF without modifying
  it, and authorize only that PDF through `available_file_paths`. Keep browser
  sessions and selection UUIDs isolated per execution.
- Keep scoring and eligibility filtering in the producer. Exclude profile
  redflags from application instructions.
- Preserve per-application browser sessions and final cleanup. Avoid retries
  that can submit the same application twice.
