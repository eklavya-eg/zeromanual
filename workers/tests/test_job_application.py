import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from pydantic import ValidationError

from workers.handlers.job_application import JobApplicationWorker, StepFailedError, RESUME_FILES
from workers.retry import RetryExhaustedError
from workers.schemas import JobEligibilityResult
from workers.settings import JobApplicationPayload, RetryPolicy, Settings

JOB_DESCRIPTION = "A backend engineering role using Python and PostgreSQL."


def payload(**overrides) -> JobApplicationPayload:
    return JobApplicationPayload(**{
        "job_url": "https://example.com/jobs/1", "job_title": "Backend Engineer",
        "company_name": "Example Company", "retry": RetryPolicy(initial_delay_seconds=0), **overrides,
    })


def mock_browser_http(monkeypatch, handler) -> None:
    client_class = httpx.Client
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr("workers.handlers.job_application.httpx.Client",
                        lambda **kwargs: client_class(transport=transport, **kwargs))


class FakeObservability:
    def __init__(self) -> None:
        self.entries = []

    def add(self, level, step, message, details=None) -> None:
        self.entries.append((level, step, message))

    def retry(self, step, attempt, delay, exc) -> None:
        self.entries.append(("warning", step, str(exc)))


def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url="postgresql://unused", broker_url="redis://unused", result_backend="redis://unused",
        browser_agent_url="http://browser-agent/invoke", worker_name="test-worker", worker_queue="test",
        profile_path=tmp_path / "profile.yaml", resume_pdf_dir=tmp_path / "resume_pdf",
        llm_provider="openai", llm_model="test",
    )


def prepare_inputs(tmp_path):
    (tmp_path / "profile.yaml").write_text("identity:\n  full_name: Candidate\n", encoding="utf-8")
    directory = tmp_path / "resume_pdf"
    directory.mkdir(exist_ok=True)
    for filename in RESUME_FILES.values():
        (directory / filename).write_bytes(b"%PDF-1.7 test " + filename.encode())


@pytest.mark.parametrize("category", [None, *RESUME_FILES])
@pytest.mark.parametrize("score", [0, 90])
def test_complete_task_uses_selected_existing_pdf(monkeypatch, tmp_path, category, score):
    prepare_inputs(tmp_path)
    observability = FakeObservability()
    calls, closed = [], []
    selected = (tmp_path / "resume_pdf" / RESUME_FILES[category or "general resume"]).resolve()
    original = selected.read_bytes()

    def browser(request):
        if request.method == "DELETE":
            closed.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(204)
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) == 1:
            assert "return the complete job description" in body["task"]
            assert body["available_file_paths"] == []
        else:
            assert body["available_file_paths"] == [str(selected)]
            assert str(selected) in body["task"]
            assert f"RESUME CATEGORY: {category or 'general resume'}" in body["task"]
            assert "Naukri's Apply flow" in body["task"]
            assert "Candidate" in body["task"]
        return httpx.Response(200, json={
            "id": body["id"], "status": "completed",
            "result": JOB_DESCRIPTION if len(calls) == 1 else "submitted",
        })

    worker = JobApplicationWorker(settings(tmp_path), observability, llm=SimpleNamespace())
    mock_browser_http(monkeypatch, browser)
    result = worker.run(payload(platform="Naukri", resume_category=category, score=score), "run-1")
    assert result.status == "succeeded"
    assert not result.resume_updated
    assert result.resume_path == str(selected)
    assert selected.read_bytes() == original
    assert len(calls) == 2
    assert calls[0]["id"] == calls[1]["id"] == result.browser_session_id
    assert closed == [result.browser_session_id]
    assert UUID(result.resume_id).version == UUID(result.browser_session_id).version == 4
    assert result.resume_id in calls[1]["task"]
    assert [entry[1] for entry in observability.entries if entry[2] == "Step succeeded"] == [
        "load_profile", "select_resume", "build_browser_task", "load_description_prompt",
        "fetch_job_description", "check_eligibility", "apply_to_job",
    ]
    assert not (tmp_path / "output").exists()


def test_payload_only_requires_job_metadata():
    value = payload()
    assert value.resume_category is None
    for field in ("job_title", "company_name", "job_url"):
        data = value.model_dump()
        del data[field]
        with pytest.raises(ValidationError):
            JobApplicationPayload.model_validate(data)
    for field in ("job_title", "company_name"):
        with pytest.raises(ValidationError):
            payload(**{field: "   "})


@pytest.mark.parametrize("category", ["unknown", "../general_resume", "AI Engineer", ""])
def test_invalid_resume_category_is_rejected(category):
    with pytest.raises(ValidationError):
        payload(resume_category=category)


@pytest.mark.parametrize("description", [None, "", "   ", "Not found", {"text": JOB_DESCRIPTION}, "x" * 50_001])
def test_invalid_job_description_stops_before_application(monkeypatch, tmp_path, description):
    prepare_inputs(tmp_path)
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability(), llm=SimpleNamespace())
    calls, closed = [], []
    monkeypatch.setattr(worker, "invoke_browser_agent", lambda **kwargs: calls.append(kwargs) or {"result": description})
    monkeypatch.setattr(worker, "close_browser_session", lambda session_id, value: closed.append(session_id))
    with pytest.raises(StepFailedError) as exc:
        worker.run(payload(), "run-1")
    assert exc.value.step == "fetch_job_description"
    assert len(calls) == 1
    assert closed == [calls[0]["session_id"]]


@pytest.mark.parametrize("override", ["missing.pdf", "resume.json"])
def test_invalid_resume_stops_before_browser(monkeypatch, tmp_path, override):
    prepare_inputs(tmp_path)
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    monkeypatch.setattr(worker, "invoke_browser_agent", lambda **kwargs: pytest.fail("Must not open browser"))
    monkeypatch.setattr(worker, "close_browser_session", lambda *args: pytest.fail("No session allocated"))
    with pytest.raises(StepFailedError) as exc:
        worker.run(payload(resume_path=str(tmp_path / override)), "run-1")
    assert exc.value.step == "select_resume"


def test_missing_category_pdf_does_not_silently_use_general_resume(tmp_path):
    prepare_inputs(tmp_path)
    (tmp_path / "resume_pdf" / "ai_engineer.pdf").unlink()
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    with pytest.raises(FileNotFoundError):
        worker.select_resume(payload(resume_category="ai engineer"))


def test_explicit_pdf_override_takes_precedence(tmp_path):
    override = tmp_path / "custom.pdf"
    override.write_bytes(b"%PDF-custom")
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    assert worker.select_resume(payload(resume_category="ai engineer", resume_path=str(override))) == override.resolve()


def test_concurrent_runs_reuse_pdf_and_isolate_browser_sessions(monkeypatch, tmp_path):
    prepare_inputs(tmp_path)
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    closed = []
    monkeypatch.setattr(worker, "invoke_browser_agent", lambda **kwargs: {"result": JOB_DESCRIPTION})
    monkeypatch.setattr(worker, "close_browser_session", lambda session_id, value: closed.append(session_id))
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: worker.run(payload(), "same-run"), range(2)))
    assert results[0].resume_path == results[1].resume_path
    assert results[0].resume_id != results[1].resume_id
    assert results[0].browser_session_id != results[1].browser_session_id
    assert sorted(closed) == sorted(result.browser_session_id for result in results)


@pytest.mark.parametrize("failure_step", ["fetch_job_description", "check_eligibility", "apply_to_job"])
def test_terminal_step_failure_stops_pipeline(monkeypatch, tmp_path, failure_step):
    prepare_inputs(tmp_path)
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    closed = []
    monkeypatch.setattr(worker, "fetch_job_description", lambda *args: JOB_DESCRIPTION)
    monkeypatch.setattr(worker, "check_eligibility", lambda **kwargs: JobEligibilityResult(is_redflag=False, reason="Eligible"))
    monkeypatch.setattr(worker, "invoke_browser_agent", lambda **kwargs: {"result": "submitted"})
    monkeypatch.setattr(worker, "close_browser_session", lambda session_id, value: closed.append(session_id))
    def fail(*args, **kwargs):
        raise RuntimeError("Step failed")
    method = "invoke_browser_agent" if failure_step == "apply_to_job" else failure_step
    monkeypatch.setattr(worker, method, fail)
    with pytest.raises(StepFailedError) as exc:
        worker.run(payload(), "run-1")
    assert exc.value.step == failure_step
    assert len(closed) == 1


@pytest.mark.parametrize("agent_url", ["http://browser-agent/invoke", "http://browser-agent/browser/invoke"])
def test_browser_agent_waits_for_queued_instruction_without_resubmitting(
    monkeypatch, tmp_path: Path, agent_url: str
) -> None:
    config = settings(tmp_path).model_copy(update={"browser_agent_url": agent_url})
    worker = JobApplicationWorker(config, FakeObservability())
    session_id = "a174dc08-856c-4cb8-9fa0-f68700f451b5"
    task_id = "b174dc08-856c-4cb8-9fa0-f68700f451b5"
    calls = []

    def browser(request):
        calls.append(request)
        if request.method == "POST":
            assert json.loads(request.content)["id"] == session_id
            return httpx.Response(202, json={"status": "queued", "task_id": task_id, "id": session_id})
        assert str(request.url) == f"{agent_url.rsplit('/', 1)[0]}/instructions/{task_id}"
        if len(calls) == 2:
            raise httpx.ReadTimeout("Polling timed out", request=request)
        if len(calls) == 3:
            return httpx.Response(200, json={"status": "running", "id": session_id})
        return httpx.Response(200, json={
            "status": "completed", "id": session_id,
            "response": {"status": "completed", "result": JOB_DESCRIPTION, "id": session_id},
        })

    mock_browser_http(monkeypatch, browser)
    monkeypatch.setattr("workers.handlers.job_application.time.sleep", lambda delay: None)
    result = worker.invoke_browser_agent(task="Read the description", payload=payload(), session_id=session_id)
    assert result["result"] == JOB_DESCRIPTION
    assert [request.method for request in calls] == ["POST", "GET", "GET", "GET"]


@pytest.mark.parametrize("response", [
    {"status": "failed", "errors": ["Unable to open job"]},
    {"status": "unexpected"},
    {"status": "completed", "id": "another-session"},
    ["not an object"],
])
def test_browser_agent_rejects_failed_or_invalid_responses(monkeypatch, tmp_path: Path, response) -> None:
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    mock_browser_http(monkeypatch, lambda request: httpx.Response(200, json=response))
    with pytest.raises((RuntimeError, ValueError)):
        worker.invoke_browser_agent(task="Read description", payload=payload(), session_id="session-1")


def test_browser_agent_does_not_replay_submission_after_read_timeout(monkeypatch, tmp_path: Path) -> None:
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    calls = []

    def browser(request):
        calls.append(request)
        raise httpx.ReadTimeout("Response lost after submitting", request=request)

    mock_browser_http(monkeypatch, browser)
    with pytest.raises(httpx.ReadTimeout):
        worker.invoke_browser_agent(task="Apply to job", payload=payload(), session_id="session-1")
    assert len(calls) == 1


@pytest.mark.parametrize("record", [
    {"status": "failed", "error": "Browser crashed", "response": None},
    {"status": "failed", "response": {"status": "failed", "errors": ["Job closed"]}},
    {"status": "unexpected"},
    {"status": "running", "id": "wrong-session"},
])
def test_queued_browser_failures_are_not_treated_as_success(monkeypatch, tmp_path: Path, record) -> None:
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    calls = []

    def browser(request):
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(202, json={
                "status": "accepted", "id": "session-1",
                "task_id": "b174dc08-856c-4cb8-9fa0-f68700f451b5",
            })
        return httpx.Response(200, json={"id": "session-1", **record})

    mock_browser_http(monkeypatch, browser)
    with pytest.raises((RuntimeError, ValueError)):
        worker.invoke_browser_agent(task="Apply", payload=payload(), session_id="session-1")
    assert [request.method for request in calls] == ["POST", "GET"]


def test_queued_browser_instruction_has_a_bounded_wait(monkeypatch, tmp_path: Path) -> None:
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    calls = []
    ticks = iter([0, 0, 601, 601])
    monkeypatch.setattr("workers.handlers.job_application.time", SimpleNamespace(
        monotonic=lambda: next(ticks), sleep=lambda delay: None
    ))

    def browser(request):
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(202, json={
                "status": "queued", "id": "session-1",
                "task_id": "b174dc08-856c-4cb8-9fa0-f68700f451b5",
            })
        return httpx.Response(200, json={"status": "running", "id": "session-1"})

    mock_browser_http(monkeypatch, browser)
    with pytest.raises(TimeoutError, match="Timed out waiting"):
        worker.invoke_browser_agent(task="Apply", payload=payload(), session_id="session-1")
    assert [request.method for request in calls] == ["POST", "GET"]


def test_browser_agent_retries_connection_failures(monkeypatch, tmp_path: Path) -> None:
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    calls = []

    def browser(request):
        calls.append(request)
        raise httpx.ConnectError("Could not connect", request=request)

    mock_browser_http(monkeypatch, browser)
    with pytest.raises(RetryExhaustedError):
        worker.invoke_browser_agent(task="Read description", payload=payload(), session_id="session-1")
    assert len(calls) == 3
