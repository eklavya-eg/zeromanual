from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field, HttpUrl, field_validator

BASE_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BASE_DIR.parent
STATIC_DIR = REPO_DIR / "static"

ResumeCategory = Literal[
    "general resume", "software engineer", "ai engineer", "devops engineer", "backend engineer"
]
load_dotenv(BASE_DIR / ".env")


class RetryPolicy(BaseModel):
    strategy: Literal["fixed", "exponential"] = "exponential"
    max_attempts: int = Field(default=3, ge=1, le=10)
    initial_delay_seconds: float = Field(default=2, ge=0, le=300)
    max_delay_seconds: float = Field(default=30, ge=0, le=900)


class JobApplicationPayload(BaseModel):
    job_url: HttpUrl
    job_title: str = Field(min_length=1, max_length=500)
    company_name: str = Field(min_length=1, max_length=500)
    package: str = Field(default="NA", min_length=1, max_length=100)
    experience: str = Field(default="NA", min_length=1, max_length=10)
    location: list[str] = Field(default_factory=list)
    score: int = Field(default=0, ge=0, le=100)
    platform: str = Field(default="NA", min_length=1, max_length=160)
    resume_category: ResumeCategory | None = None
    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    profile_path: str | None = None
    resume_path: str | None = None
    max_browser_steps: int = Field(default=100, ge=1, le=500)

    @field_validator("package", "experience", mode="before")
    @classmethod
    def normalize_numeric_metadata(cls, value: Any) -> Any:
        # Crawlers publish numeric pay/experience; preserve zero as a valid value.
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
        return "NA" if value is None else value

    @field_validator("job_title", "company_name", mode="before")
    @classmethod
    def strip_job_metadata(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    @field_validator("package", "platform", mode="before")
    @classmethod
    def normalize_optional_metadata(cls, value: Any) -> Any:
        if value is None:
            return "NA"
        if isinstance(value, str):
            value = value.strip()
            if value.lower() in {"", "na", "n/a", "not disclosed", "not mentioned"}:
                return "NA"
        return value


class Settings(BaseModel):
    database_url: str
    broker_url: str
    result_backend: str
    browser_agent_url: str
    worker_name: str
    worker_queue: str
    profile_path: Path
    resume_pdf_dir: Path = STATIC_DIR / "resume_pdf"
    llm_provider: Literal["openai", "openrouter"]
    llm_model: str


def _resolve(path: str) -> Path:
    value = Path(path)
    return value if value.is_absolute() else REPO_DIR / value


def load_settings() -> Settings:
    import os

    provider = os.getenv("LLM_PROVIDER", "openrouter")
    model = (
        os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        if provider == "openai"
        else os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3.5-super-vl:free")
    )
    return Settings(
        database_url=os.environ["DATABASE_URL"],
        broker_url=os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:6379/1"),
        result_backend=os.getenv("CELERY_RESULT_BACKEND", "redis://127.0.0.1:6379/2"),
        browser_agent_url=os.getenv("BROWSER_AGENT_URL", "http://127.0.0.1:8001/invoke"),
        worker_name=os.getenv("WORKER_NAME", "job-application-worker"),
        worker_queue=os.getenv("WORKER_QUEUE", "job-applications"),
        profile_path=_resolve(os.getenv("PROFILE_DATA_PATH", "static/profile.yaml")),
        resume_pdf_dir=_resolve(os.getenv("RESUME_PDF_DIR", "static/resume_pdf")),
        llm_provider=provider,
        llm_model=model,
    )
