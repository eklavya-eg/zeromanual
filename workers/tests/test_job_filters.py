import pytest

from workers.handlers.job_application import JobApplicationWorker
from workers.jobs import canonical_job_url
from test_job_application import FakeObservability, settings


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


@pytest.mark.parametrize("text", ["", "- a list", "a scalar"])
def test_profile_requires_an_object(tmp_path, text):
    path = tmp_path / "profile.yaml"
    path.write_text(text, encoding="utf-8")
    worker = JobApplicationWorker(settings(tmp_path), FakeObservability())
    with pytest.raises(ValueError, match="Profile YAML must contain an object"):
        worker.load_profile(path)
