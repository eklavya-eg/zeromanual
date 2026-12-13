import pytest

from workers.prompts import load_browser_prompt
from workers.settings import REPO_DIR, STATIC_DIR, load_settings
from test_job_application import payload


@pytest.mark.parametrize("platform", ["Naukri", "naukri", " NAUKRI "])
def test_naukri_prompts_are_case_insensitive(platform):
    assert "Naukri" in load_browser_prompt(platform)


@pytest.mark.parametrize("platform", ["NA", "LinkedIn", "new platform", "../../naukri", r"..\naukri"])
def test_unregistered_platforms_use_generic_prompt(platform):
    assert load_browser_prompt(platform) == load_browser_prompt("default")


def test_new_platform_is_loaded_from_its_directory(monkeypatch, tmp_path):
    directory = tmp_path / "example_jobs"
    directory.mkdir()
    (directory / "apply.txt").write_text("Example application prompt")
    monkeypatch.setattr("workers.prompts.PROMPT_DIR", tmp_path)
    assert load_browser_prompt("Example Jobs") == "Example application prompt"
    (directory / "apply.txt").write_text(" ")
    with pytest.raises(ValueError, match="Empty browser prompt"):
        load_browser_prompt("Example Jobs")


def test_missing_platform_prompt_fails_before_browser(monkeypatch, tmp_path):
    from workers.handlers.job_application import JobApplicationWorker, StepFailedError
    from test_job_application import FakeObservability, prepare_inputs, settings

    prepare_inputs(tmp_path)
    (tmp_path / "example_jobs").mkdir()
    monkeypatch.setattr("workers.prompts.PROMPT_DIR", tmp_path)
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    monkeypatch.setattr(worker, "invoke_browser_agent", lambda **kwargs: pytest.fail("Must not open browser"))
    monkeypatch.setattr(worker, "close_browser_session", lambda *args: pytest.fail("No session allocated"))
    with pytest.raises(StepFailedError) as exc:
        worker.run(payload(platform="Example Jobs"), "run-1")
    assert exc.value.step == "build_browser_task"
    assert isinstance(exc.value.cause, FileNotFoundError)


@pytest.mark.parametrize("pay, experience", [(18, 3), (0, 0), (12.5, None), ("NA", "NA")])
def test_crawler_numeric_metadata_is_accepted(pay, experience):
    value = payload(package=pay, experience=experience)
    assert value.package == str(pay)
    assert value.experience == ("NA" if experience is None else str(experience))


def test_defaults_and_existing_profile_env_use_shared_static(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    monkeypatch.setenv("PROFILE_DATA_PATH", "static/profile.yaml")
    monkeypatch.setenv("RESUME_DATA_PATH", "static/resume.json")
    monkeypatch.delenv("RESUME_PDF_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    config = load_settings()
    assert config.profile_path == STATIC_DIR / "profile.yaml"
    assert config.resume_pdf_dir == STATIC_DIR / "resume_pdf"
    monkeypatch.setenv("RESUME_PDF_DIR", "custom/resumes")
    assert load_settings().resume_pdf_dir == REPO_DIR / "custom/resumes"
    monkeypatch.setenv("PROFILE_DATA_PATH", str(tmp_path / "profile.yaml"))
    monkeypatch.setenv("RESUME_PDF_DIR", str(tmp_path / "resumes"))
    assert load_settings().profile_path == tmp_path / "profile.yaml"
    assert load_settings().resume_pdf_dir == tmp_path / "resumes"
