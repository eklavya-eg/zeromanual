import pytest

from workers.prompts import load_browser_prompt
from workers.settings import REPO_DIR, STATIC_DIR, load_settings
from test_job_application import payload


@pytest.mark.parametrize("platform", ["Naukri", "naukri", " NAUKRI "])
@pytest.mark.parametrize("stage", ["fetch_job_description", "apply"])
def test_naukri_prompts_are_case_insensitive(platform, stage):
    assert "Naukri" in load_browser_prompt(platform, stage)


@pytest.mark.parametrize("platform", ["NA", "LinkedIn", "new platform", "../../naukri", r"..\naukri"])
def test_unregistered_platforms_use_generic_prompt(platform):
    assert load_browser_prompt(platform, "apply") == load_browser_prompt("default", "apply")


def test_new_platform_is_loaded_from_its_directory(monkeypatch, tmp_path):
    directory = tmp_path / "example_jobs"
    directory.mkdir()
    (directory / "apply.txt").write_text("Example application prompt")
    monkeypatch.setattr("workers.prompts.PROMPT_DIR", tmp_path)
    assert load_browser_prompt("Example Jobs", "apply") == "Example application prompt"
    with pytest.raises(FileNotFoundError):
        load_browser_prompt("Example Jobs", "fetch_job_description")
    (directory / "apply.txt").write_text(" ")
    with pytest.raises(ValueError, match="Empty browser prompt"):
        load_browser_prompt("Example Jobs", "apply")


def test_invalid_prompt_stage_is_rejected():
    with pytest.raises(ValueError):
        load_browser_prompt("Naukri", "../apply")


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
