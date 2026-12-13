from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from workers.handlers.job_application import JobApplicationWorker
from workers.jobs import canonical_job_url
from workers.schemas import JobEligibilityResult
from test_job_application import FakeObservability, JOB_DESCRIPTION, payload, settings, prepare_inputs


@pytest.mark.parametrize('value, expected', [
    ('https://WWW.Naukri.com/jobs/123?tracking=one#apply', 'www.naukri.com/jobs/123'),
    ('http://www.naukri.com/jobs/123?source=two', 'www.naukri.com/jobs/123'),
    ('www.naukri.com/jobs/123', 'www.naukri.com/jobs/123'),
    ('https://example.com', 'example.com/'),
    ('https://example.com:443/Case/Sensitive', 'example.com/Case/Sensitive'),
    ('http://example.com:8080/job?x=1', 'example.com:8080/job'),
])
def test_canonical_url(value, expected):
    assert canonical_job_url(value) == expected
    assert canonical_job_url(expected) == expected


def test_canonical_url_rejects_credentials_and_invalid_scheme():
    for url in ['https://user:password@example.com/job', 'ftp://example.com/job', '']:
        with pytest.raises(ValueError):
            canonical_job_url(url)


@pytest.mark.parametrize("score", [0, 90])
def test_redflag_stops_before_application(monkeypatch, tmp_path, score):
    prepare_inputs(tmp_path)
    calls = []
    observability = FakeObservability()

    def generate(**kwargs):
        calls.append(kwargs)
        assert "redflags" in kwargs["prompt"]
        assert "Data Scientist" in kwargs["prompt"]
        assert "Do not tailor a resume" in kwargs["prompt"]
        assert kwargs["schema"] is JobEligibilityResult
        return JobEligibilityResult(is_redflag=True, reason="Data scientist role is excluded.")

    worker = JobApplicationWorker(settings(tmp_path), observability, llm=SimpleNamespace(generate=generate))
    monkeypatch.setattr(worker, "load_profile", lambda path: {"redflags": ["No data scientist roles"]})
    browser_calls, closed = [], []
    monkeypatch.setattr(worker, "invoke_browser_agent", lambda **kwargs: browser_calls.append(kwargs) or {"result": JOB_DESCRIPTION})
    monkeypatch.setattr(worker, "close_browser_session", lambda session_id, value: closed.append(session_id))
    result = worker.run(payload(job_title="Data Scientist", score=score), "redflag-run")
    assert closed == [result.browser_session_id]
    assert result.status == "skipped"
    assert result.skip_reason == "redflag"
    assert result.resume_id is result.resume_path is result.browser_result is None
    assert len(calls) == len(browser_calls) == 1
    assert browser_calls[0].get("resume_path") is None


@pytest.mark.parametrize("data", [
    {"reason": "Missing decision"}, {"is_redflag": True},
    {"is_redflag": False, "reason": ""},
    {"is_redflag": False, "reason": "Eligible", "resume": {"name": "Candidate"}},
])
def test_invalid_eligibility_decisions_fail_closed(data):
    with pytest.raises(ValidationError):
        JobEligibilityResult.model_validate(data)


def test_strict_eligibility_schema():
    from workers.llm import strict_json_schema
    schema = strict_json_schema(JobEligibilityResult)
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"is_redflag", "reason"}


def test_profile_rejects_malformed_redflags_before_any_llm_call(tmp_path):
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability(), llm=SimpleNamespace())
    for text in ['redflags: no data jobs', 'redflags: [""]', 'redflags: [123]']:
        path = tmp_path / 'profile.yaml'
        path.write_text(text)
        with pytest.raises(ValueError, match='redflags'):
            worker.load_profile(path)


def test_nonredflag_decision_only_checks_eligibility(tmp_path):
    calls = []
    llm = SimpleNamespace(generate=lambda **kwargs: calls.append(kwargs) or {
        "is_redflag": False, "reason": "Eligible backend job",
    })
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability(), llm=llm)
    result = worker.check_eligibility(job_description=JOB_DESCRIPTION, profile={"redflags": ["No sales roles"]}, payload=payload())
    assert not result.is_redflag
    assert len(calls) == 1
    assert set(calls[0]["schema"].model_fields) == {"is_redflag", "reason"}


def test_empty_redflags_need_no_llm(tmp_path):
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability(), llm=SimpleNamespace())
    assert not worker.check_eligibility(job_description=JOB_DESCRIPTION, profile={}, payload=payload()).is_redflag
