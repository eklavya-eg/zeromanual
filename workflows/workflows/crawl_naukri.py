import argparse
import json
import logging
import time
from pathlib import Path
from typing import Annotated, Any, Literal, Optional, Sequence
from uuid import UUID, uuid4

import httpx
from celery import Celery
from openai import APIConnectionError, APITimeoutError, RateLimitError
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, HttpUrl, WithJsonSchema, field_validator

from workflows.settings import RetryPolicy, Settings, load_settings
from workflows.utils.retry import retry_call
from workflows.utils.llm import StructuredLLM

logger = logging.getLogger(__name__)
JOB_APPLICATION_TASK = "workers.apply_to_job"

class CrawlNaukriPayloadBreadCrumb(BaseModel):

    bredcrumb_visits: list[Annotated[str, Field(min_length=1, max_length=400)]] = Field(
        default_factory=lambda: ["Applies", "Handpicked for you", "Recent Activity", "Profile", "Preferences", "You might like"],
        validation_alias=AliasChoices("breadcrumb_visits", "bredcrumb_visits"),
        max_length=50,
    )
class CrawlNaukriPayload(CrawlNaukriPayloadBreadCrumb):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, validate_default=True)

    naukri_url: HttpUrl = "https://www.naukri.com/mnjuser/recommendedjobs"

    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    max_browser_steps: int = Field(default=100, ge=1, le=500)
    browser_timeout_seconds: float = Field(default=600, gt=0, le=86400)
    poll_interval_seconds: float = Field(default=1, gt=0, le=30)


class CrawledJobData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    job_url: Annotated[HttpUrl, WithJsonSchema({"type": "string"})]
    company_name: str = Field(min_length=1, max_length=500)
    job_title: str = Field(min_length=1, max_length=500)
    rating: Optional[float] = Field(default=None)
    experience_min: Optional[int] = Field(default=None)
    pay_max: Optional[int] = Field(default=None, description="in lpa and inr")
    location: Optional[list[str]] = Field(default=None)
    skills: Optional[list[str]] = Field(default=None)
    resume_category: Optional[Literal["general resume", "software engineer", "ai engineer", "devops engineer", "backend engineer"]] = Field(default=None, description="resume profile to be used for this application")



class ScoredJobData(CrawledJobData):
    score: int = Field(default=0, ge=0, le=100, description="keep it between 0-100")


    # Job Title: AI Engineer
    # Company: Accion Labs
    # Rating: 3.5
    # Reviews: 693
    # Experience: 3-6 Yrs
    # Salary: Not disclosed
    # Location: Mumbai, Pune, Ben...
    # Description: Skillsets needed: Programming language: Python or Go Agent SDK: Google ADK ...
    # Skills: Artificial Intelligence, Google, Orchestration, Python, MCP, Vertex, Adk
    # Posted: 2 Days Ago

class CrawledJobsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jobs: list[CrawledJobData]


class CrawlNaukri:
    def __init__(
        self,
        config: dict[str, Any] | CrawlNaukriPayload | None = None,
        *,
        settings: Settings | None = None,
        llm: StructuredLLM | None = None,
        producer: Celery | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.config = config if isinstance(config, CrawlNaukriPayload) else CrawlNaukriPayload.model_validate({} if config is None else config)
        self.settings = settings or load_settings()
        self.llm = llm
        self.producer = producer
        self.transport = transport
        self.conditional_filter = True
        self.score_model : Literal["ai", "system"] = "system"
        self.job_title_blacklist = {"student", "train", "java", "sr. ", "sr ", "senior", "trainee", "fullstack", "frontend", "ui", "data science", "data engineer", "data analyst", "data scientist", "data architect", "analyst", "full stack", "full-stack", "ui/ux", "business analyst", "bi", "tableau", "bi developer", "support", "front end", "lead"}

    @staticmethod
    def _on_retry(attempt: int, delay: float, error: Exception) -> None:
        logger.warning("Browser/LLM request failed; retry %s in %.1fs (%s)", attempt, delay, type(error).__name__)

    def extract_bredcrumbvisits(self, results: list[str]) -> list[CrawledJobData]:
        llm = self.llm or StructuredLLM(provider=self.settings.llm_provider, model=self.settings.llm_model)
        response = retry_call(
            "extract_jobs", llm.generate,
            system_prompt=(
"""
youll receive structured data, you have to return specific json format or if data is empty then return empty list but in exactly same json fomat
here is the data format:

class CrawlNaukriPayloadBreadCrumb(BaseModel):

    bredcrumb_visits: list[Annotated[str, Field(min_length=1, max_length=400)]] = Field(
        default_factory=lambda: ["Applies", "Handpicked for you", "Recent Activity", "Profile", "Preferences", "You might like"],
        validation_alias=AliasChoices("breadcrumb_visits", "bredcrumb_visits"),
        max_length=50,
    )
"""
            ),
            prompt=json.dumps(results, ensure_ascii=False),
            schema=CrawlNaukriPayloadBreadCrumb,
            policy=self.config.retry,
            retry_on=(APIConnectionError, APITimeoutError, RateLimitError),
            on_retry=self._on_retry,
        )
        validated = CrawlNaukriPayloadBreadCrumb.model_validate(response)
        return validated.bredcrumb_visits

    def extract_jobs(self, results: list[str]) -> list[CrawledJobData]:
        llm = self.llm or StructuredLLM(provider=self.settings.llm_provider, model=self.settings.llm_model)
        response = retry_call(
            "extract_jobs", llm.generate,
            system_prompt=(
"""
youll receive structured data or sometimes empty, you have to return specific json format or if data is empty then return empty but in exactly same json fomat
resume_category is a field you have to fill based on job title and company name, if you are not sure then return 'general resume' but if you are sure then return specific resume category from the list of available categories.
here is the data format:
class CrawledJobsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jobs: list[CrawledJobData]

class CrawledJobData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    job_url: Annotated[HttpUrl, WithJsonSchema({"type": "string"})]
    company_name: str = Field(min_length=1, max_length=500)
    job_title: str = Field(min_length=1, max_length=500)
    rating: Optional[float] = Field(default=None)
    experience_min: Optional[int] = Field(default=None)
    pay_max: Optional[int] = Field(default=None, description="in lpa and inr")
    location: Optional[list[str]] = Field(default=None)
    skills: Optional[list[str]] = Field(default=None)
    resume_category: Optional[Literal["general resume", "software engineer", "ai engineer", "devops engineer", "backend engineer"]] = Field(default=None, description="resume profile to be used for this application")
"""
            ),
            prompt=json.dumps(results, ensure_ascii=False),
            schema=CrawledJobsResponse,
            policy=self.config.retry,
            retry_on=(APIConnectionError, APITimeoutError, RateLimitError),
            on_retry=self._on_retry,
        )
        validated = CrawledJobsResponse.model_validate(response)
        unique: dict[str, CrawledJobData] = {}
        for job in validated.jobs:
            url = str(job.job_url).split("#", 1)[0]
            if url not in unique:
                unique[url] = job.model_copy(update={"job_url": HttpUrl(url)})
        return list(unique.values())

    def enqueue_jobs(self, jobs: Sequence[ScoredJobData | CrawledJobData]) -> list[dict[str, str]]:
        if not jobs:
            return []
        owned_producer = self.producer is None
        producer = self.producer or Celery("eye-workflow-producer", broker=self.settings.broker_url)
        published: list[dict[str, str]] = []
        try:
            for job in jobs:
                payload = {
                    "job_url": str(job.job_url),
                    "job_title": job.job_title,
                    "company_name": job.company_name,
                    "package": job.pay_max or "NA",
                    "experience": job.experience_min or "NA",
                    "location": job.location or [],
                    "score": job.score if isinstance(job, ScoredJobData) else 0,
                    "resume_category": job.resume_category if job.resume_category else "general resume",
                    "platform": "Naukri",
                    "retry": self.config.retry.model_dump(),
                    "max_browser_steps": self.config.max_browser_steps,
                }
                result = producer.send_task(
                    JOB_APPLICATION_TASK, args=[payload], queue=self.settings.worker_queue,
                    serializer="json", retry=False,
                )
                published.append({"task_id": result.id, "job_url": str(job.job_url)})
                logger.info("Published task %s for %s", result.id, job.job_url)
        except Exception as exc:
            raise RuntimeError(
                f"Job publish failed after {len(published)}/{len(jobs)} confirmed publishes; "
                f"confirmed tasks: {json.dumps(published)}. No automatic replay was attempted."
            ) from exc
        finally:
            if owned_producer:
                producer.close()
        return published

    def run(self) -> dict[str, Any]:
        """
        it extracts all jobs from recommended jobs from each title in breadcrumb.
        filter it manually and then scores it using system one model for all jobs present in each breadcrumb.
        enqueue jobs to redis for application. 
        """
        session_id = str(uuid4())

        extraction = (
            "Scroll to last to load all the available job listings and get all job listings from inspect or element's text (or any way suits you better) and return each fetched company's name, job title, absolute job URL, and INR annual pay (NA if unavailable and if range is available then consider highest in range), minimum experience required (if range is given get me lowest in range), skills in json format. No need to go to each job page you'll find such basic details outside."
        )

        results: list[str] = []
        all_jobs: list[CrawledJobData] = []

        bredcrumb_visits = self.invoke_browser_agent(task="Get breadcrumb visits from Naukri job recommendations page. Below this title 'Recommended jobs for you' you will find list of sections. Return list of sections", session_id=session_id).get("result")
        bredcrumb_visits = self.extract_bredcrumbvisits([bredcrumb_visits])
        if len(bredcrumb_visits) == 0:
            logger.warning("No breadcrumb visits found on Naukri job recommendations page")
            return {"session_id": session_id, "jobs_found": 0, "jobs_queued": 0, "tasks": []}
        else:
            logger.info("Found %d breadcrumb visits on Naukri job recommendations page: %s", len(bredcrumb_visits), bredcrumb_visits)
            self.config.bredcrumb_visits = bredcrumb_visits


        tasks = [f"Open {self.config.naukri_url}. From the same Naukri job recommendations page, open {label!r} section from breadcrumb, if this section is not there in breadcrumb return empty json format and close your task, but if this section is there navigate to it and {extraction}" for label in self.config.bredcrumb_visits[:]]
        
        for task in tasks:

            try:
                result = self.invoke_browser_agent(task=task, session_id=session_id)
            except RuntimeError:
                continue

            text = result.get("result")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Browser agent completed without crawl output")
            results.append(text)
            jobs = self.extract_jobs([text])
            if len(jobs) == 0:
                logger.warning("No jobs found for task %r", task)
                continue

            if self.conditional_filter:
                jobs = self.conditional_filtering(jobs)
            
            all_jobs.extend(jobs)

        all_jobs = list({job.job_url: job for job in all_jobs}.values())  # deduplicate jobs by job_url

        if self.score_model == "ai":
            scored_jobs = self.ai_scoring(all_jobs)
        else:
            scored_jobs = self.system_scoring(all_jobs)
        published = self.enqueue_jobs(scored_jobs)
        return {"session_id": session_id, "jobs_found": len(scored_jobs), "jobs_queued": len(published), "tasks": published}

    def conditional_filtering(self, jobs: list[CrawledJobData]) -> list[CrawledJobData]:
        job_title_blacklist = self.job_title_blacklist
        jobs = [job for job in jobs if not any(black in job.job_title.lower() for black in job_title_blacklist)] # filtering out jobs with blacklisted keywords in job title
        return jobs

    def system_scoring(self, jobs: list[CrawledJobData], cap: int = 70) -> list[ScoredJobData]:
        # job title
        fav = {"ai", "sde", "software engineer", "software developer", "backend", "forward deployed engineer", "fde", "deployed", "devops", "deployment", "deploy", "product engineer", "product", "ai engineer"}
        fav_location_1 = {"new delhi", "newdelhi", "delhi", "gurugram", "gurgaon", "noida"}
        fav_location_2 = {"pune", "mumbai", "hyderabad", "bangalore", "bengaluru", "chennai"}
        scored_jobs: list[ScoredJobData] = []
        for job in jobs:
            score = 0
            if any(word in job.job_title.lower() for word in fav):
                score += 20
            if job.rating and job.rating >= 3.9:
                score += 20
            if job.experience_min is not None and job.experience_min <= 3:
                score += 20
            if job.pay_max and job.pay_max >= 12:
                score += 20
            if job.location and any(loc.lower() in fav_location_1 for loc in job.location):
                score += 20
            elif job.location and any(loc.lower() in fav_location_2 for loc in job.location):
                score += 10
            scored_jobs.append(ScoredJobData(**job.model_dump(), score=score))
        scored_jobs = sorted(scored_jobs, key=lambda x: x.score, reverse=True)
        return scored_jobs[:cap]
    
    def ai_scoring(self, jobs: list[CrawledJobData]) -> list[ScoredJobData]:
        return [ScoredJobData(**job.model_dump()) for job in jobs]

    def invoke_browser_agent(
        self,
        *,
        task: str,
        session_id: str,
    ) -> dict[str, Any]:
        session_id = str(UUID(session_id))
        deadline = time.monotonic() + self.config.browser_timeout_seconds
        with httpx.Client(transport=self.transport) as client:
            def request(method: str, url: str, **kwargs: Any) -> dict[str, Any]:
                # Retrying a POST after a lost response could execute an instruction twice.
                retry_on = (
                    (httpx.TransportError,) if method == "GET"
                    else (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
                )

                def send() -> httpx.Response:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Timed out waiting for the browser instruction")
                    return client.request(
                        method, url, timeout=httpx.Timeout(remaining, connect=min(10, remaining)), **kwargs,
                    )

                response = retry_call(
                    "invoke_browser_agent", send, policy=self.config.retry,
                    retry_on=retry_on, on_retry=self._on_retry,
                )
                response.raise_for_status()
                value = response.json()
                if not isinstance(value, dict):
                    raise ValueError("Browser agent response must be an object")
                return value

            invoke_url = str(self.settings.browser_agent_url)
            value = request("POST", invoke_url, json={
                "task": task, "max_steps": self.config.max_browser_steps, "id": session_id,
            })
            if value.get("status") in {"accepted", "queued"}:
                if value.get("id") != session_id:
                    raise ValueError("Browser agent returned a different browser session")
                instruction_id = str(UUID(value.get("instruction_id") or value["task_id"]))
                instruction_url = str(httpx.URL(invoke_url).join(f"instructions/{instruction_id}"))
                while True:
                    record = request("GET", instruction_url)
                    if record.get("id") != session_id or record.get("task_id") != instruction_id:
                        raise ValueError("Browser instruction does not match the requested session/task")
                    if record.get("status") == "failed":
                        raise RuntimeError(f"Browser instruction failed: {record.get('error') or record.get('response')}")
                    if record.get("status") == "completed":
                        value = record.get("response")
                        if not isinstance(value, dict):
                            raise ValueError("Completed browser instruction is missing its response")
                        break
                    if record.get("status") not in {"queued", "running"}:
                        raise ValueError("Browser instruction returned an unexpected status")
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Timed out waiting for the browser instruction")
                    time.sleep(min(self.config.poll_interval_seconds, remaining))

            if value.get("status") == "failed":
                raise RuntimeError(f"Browser agent failed: {value.get('errors')}")
            if value.get("status") != "completed":
                raise ValueError("Browser agent did not return a completed instruction")
            if value.get("id") != session_id:
                raise ValueError("Browser agent returned a different browser session")
            return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Crawl Naukri and enqueue Celery job application tasks")
    parser.add_argument("--config", type=Path, help="Optional crawl configuration JSON file")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    config = json.loads(args.config.read_text(encoding="utf-8")) if args.config else {}
    try:
        summary = CrawlNaukri(config).run()
    except Exception:
        logger.exception("Naukri crawl/publish failed")
        raise SystemExit(1)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()