import json
from pathlib import Path


ACCESS_LOG = Path("/app/access.log")
REPORT = Path("/app/report.json")
EXPECTED_LOG = (
    "192.168.0.1 - - [16/Jun/2026:10:00:01 +0000] \"GET /index.html HTTP/1.1\" 200 1024\n"
    "192.168.0.2 - - [16/Jun/2026:10:00:02 +0000] \"GET /about.html HTTP/1.1\" 200 512\n"
    "192.168.0.1 - - [16/Jun/2026:10:00:03 +0000] \"GET /index.html HTTP/1.1\" 200 1024\n"
    "10.0.0.5 - - [16/Jun/2026:10:00:04 +0000] \"POST /api/login HTTP/1.1\" 401 64\n"
    "192.168.0.2 - - [16/Jun/2026:10:00:05 +0000] \"GET /index.html HTTP/1.1\" 200 1024\n"
    "10.0.0.5 - - [16/Jun/2026:10:00:06 +0000] \"GET /about.html HTTP/1.1\" 200 512\n"
)


def load_report():
    return json.loads(REPORT.read_text(encoding="utf-8"))


def test_criterion_1_input_log_is_unchanged():
    """Criterion 1: /app/access.log is read without modification."""
    assert ACCESS_LOG.read_text(encoding="utf-8") == EXPECTED_LOG


def test_criterion_2_report_is_valid_json_object():
    """Criterion 2: /app/report.json is a valid JSON object."""
    assert isinstance(load_report(), dict)


def test_criterion_3_report_has_exact_keys():
    """Criterion 3: the report contains exactly the three required keys."""
    assert set(load_report()) == {"total_requests", "unique_ips", "top_path"}


def test_criterion_4_total_requests():
    """Criterion 4: total_requests equals the nonblank log-line count."""
    report = load_report()
    assert type(report["total_requests"]) is int
    assert report["total_requests"] == 6


def test_criterion_5_unique_ips():
    """Criterion 5: unique_ips equals the distinct client-field count."""
    report = load_report()
    assert type(report["unique_ips"]) is int
    assert report["unique_ips"] == 3


def test_criterion_6_top_path():
    """Criterion 6: top_path is the most frequent quoted request path."""
    report = load_report()
    assert type(report["top_path"]) is str
    assert report["top_path"] == "/index.html"
