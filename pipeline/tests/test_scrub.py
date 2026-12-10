"""Seeded secrets/PII set (FR-05): every secret must be gone after scrubbing,
and ordinary titles must survive."""

import pytest

from pipestory.scrub import Scrubber, is_id_like

JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4ifQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"

# (text, [substrings that must not survive])
SEEDED = [
    (f"jwt.io - {JWT} - Google Chrome", [JWT, "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"]),
    ("curl -H 'Authorization: Bearer sk_" "live_51Hc9aXyZabcdef0123456789' api", ["sk_" "live_51Hc9aXyZabcdef0123456789"]),
    ("Bearer abcdefghijklmnop.qrstuvwx", ["abcdefghijklmnop.qrstuvwx"]),
    ("aws configure AKIAIOSFODNN7EXAMPLE done", ["AKIAIOSFODNN7EXAMPLE"]),
    ("export AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", ["wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"]),
    ("AWS_SESSION_TOKEN: FwoGZXIvYXdzEBYaDHqa0AP1cTfoo", ["FwoGZXIvYXdzEBYaDHqa0AP1cTfoo"]),
    (".env - DATABASE_URL=postgres://admin:hunter2@db.internal:5432/prod", ["hunter2", "admin:hunter2"]),
    ("API_KEY=9f8e7d6c5b4a3210 - Notepad", ["9f8e7d6c5b4a3210"]),
    ("config: password=Sup3rS3cret! ok", ["Sup3rS3cret!"]),
    ("Password: hunter22 - KeePass", ["hunter22"]),
    ("client_secret=abc123def456", ["abc123def456"]),
    ("github token: ghp_16C7e42F292c6912E7710c838347Ae178B4a", ["ghp_16C7e42F292c6912E7710c838347Ae178B4a"]),
    ("Inbox (3) - budi.santoso@example.co.id - Gmail", ["budi.santoso@example.co.id"]),
    ("Email from jane.doe+work@company.com", ["jane.doe+work@company.com"]),
    ("Call +62 812-3456-7890 tomorrow", ["812-3456-7890", "+62 812"]),
    ("WhatsApp - 0812 3456 7890", ["0812 3456 7890"]),
    ("Office (021) 555-1234 ext", ["555-1234"]),
    ("ssh root@10.20.30.40 - Terminal", ["10.20.30.40"]),
    ("Grafana http://192.168.1.15:3000/d/abc", ["192.168.1.15"]),
    ("ping 2001:0db8:85a3:0000:0000:8a2e:0370:7334", ["2001:0db8:85a3:0000:0000:8a2e:0370:7334"]),
    ("ping fe80::1ff:fe23:4567:890a", ["fe80::1ff:fe23:4567:890a"]),
    ("Airflow - airflow.corp.acme.local - DAGs", ["airflow.corp.acme.local"]),
    ("https://jira.corp.acme.local/browse/DATA-123", ["jira.corp.acme.local"]),
    ("https://shop.example.com/checkout?session=abc123&card=4111111111111111#pay", ["session=abc123", "4111111111111111", "#pay"]),
    ("https://example.com/reset?token=deadbeefcafebabe", ["deadbeefcafebabe"]),
    ("https://app.example.com/users/123456/orders/9f86d081884c7d659a2feaa0c55ad015", ["123456", "9f86d081884c7d659a2feaa0c55ad015"]),
    ("https://docs.example.com/item/550e8400-e29b-41d4-a716-446655440000/edit", ["550e8400-e29b-41d4-a716-446655440000"]),
    ("https://user:pa55word@example.com/x", ["pa55word"]),
    ("https://drive.example.com/file/d/1aBcDeFgHiJkLmNoPqRsTuVwXyZ012345/view", ["1aBcDeFgHiJkLmNoPqRsTuVwXyZ012345"]),
    ("auth=Zm9vYmFyYmF6cXV4 in log", ["Zm9vYmFyYmF6cXV4"]),
    ("SLACK_WEBHOOK=https://hooks.example.com/services/T000/B000/XXXXXXXX", ["T000/B000/XXXXXXXX", "XXXXXXXX"]),
    ("sessionid=7c9e6679f4a6 cookie", ["7c9e6679f4a6"]),
    ("Contact: ops-team@pipestory.dev or +1 (415) 555-0132", ["ops-team@pipestory.dev", "555-0132"]),
    ("signature=AbCdEf123456 verified", ["AbCdEf123456"]),
    ("PGPASSWORD=s3cr3t psql", ["s3cr3t"]),
    ("psql postgres://admin:hunter2@db.example.com/prod", ["hunter2", "admin:hunter2"]),
    ("mongodb+srv://svc_user:Pa55w0rd@cluster0.example.net", ["Pa55w0rd"]),
    ("Token abcdefghijklmnopqrstuvwx1234", ["abcdefghijklmnopqrstuvwx1234"]),
]

KEEP = [
    "main.rs - pipe-story - Visual Studio Code",
    "Meeting at 10:30:00 - Calendar",
    "2026-11-27 daily report.xlsx - Excel",
    "Partition pruning in ClickHouse - Stack Overflow - Google Chrome",
    "Python 3.12.3 release notes",
    "OAuth: Getting started - Google Chrome",
    "Episode 27 · Friday, 27 November",
]


@pytest.fixture
def scrubber():
    return Scrubber(internal_hostnames=["corp.acme.local", "*.internal"])


@pytest.mark.parametrize("text,secrets", SEEDED)
def test_seeded_secrets_are_redacted(scrubber, text, secrets):
    out = scrubber.scrub_text(text)
    for s in secrets:
        assert s not in out, f"leak {s!r} in {out!r}"


def test_seeded_set_has_zero_leaks_in_aggregate(scrubber):
    leaks = []
    for text, secrets in SEEDED:
        out = scrubber.scrub_text(text)
        leaks += [s for s in secrets if s in out]
    assert leaks == []
    assert scrubber.total() >= len(SEEDED)
    assert set(scrubber.stats()) >= {"jwt", "bearer_token", "aws_key", "key_value", "email", "phone", "ip", "internal_host", "url_query"}


@pytest.mark.parametrize("text", KEEP)
def test_ordinary_titles_survive(scrubber, text):
    assert scrubber.scrub_text(text) == text


def test_url_rules(scrubber):
    assert scrubber.scrub_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "https://www.youtube.com/watch"
    assert scrubber.scrub_url("https://github.com/kubade123/pipe-story/pull/12#discussion") == "https://github.com/kubade123/pipe-story/pull/12"
    assert scrubber.scrub_url("https://x.com/a/12345678") == "https://x.com/a/:id"
    assert scrubber.scrub_url("http://10.0.0.5:8080/admin") == "http://[ip]/admin"
    assert scrubber.scrub_url("https://grafana.internal/d/x") == "https://[internal-host]/d/x"


def test_id_like():
    assert is_id_like("123456")
    assert is_id_like("550e8400-e29b-41d4-a716-446655440000")
    assert is_id_like("9f86d081884c")
    assert not is_id_like("pipe-story")
    assert not is_id_like("2024")
    assert not is_id_like("getting-started-with-duckdb-2")
    assert not is_id_like("12")


def test_stats_never_contain_secrets(scrubber):
    scrubber.scrub_text("password=hunter22 me@example.com")
    blob = repr(scrubber.stats())
    assert "hunter22" not in blob and "example.com" not in blob


# bare vendor tokens, key blocks, card numbers, NIK and PINs, with nothing like "token:" in front.
# (text, the part that must not survive)
def _fake(prefix: str, n: int = 36) -> str:
    return prefix + "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9cF1hJ3kL5"[:n]


VENDOR = [
    (f"{_fake('ghp_')} - Notepad", _fake("ghp_")),
    (f"{_fake('github_pat_11AAAA', 30)} - Chrome", _fake("github_pat_11AAAA", 30)),
    (f"curl {_fake('sk-proj-', 30)}", _fake("sk-proj-", 30)),
    (f"{_fake('sk-ant-api03-', 30)}", _fake("sk-ant-api03-", 30)),
    ("xo" "xb-1234567890-abcdefghijkl", "xo" "xb-1234567890-abcdefghijkl"),
    ("xo" "xp-1234567890-abcdefghijkl", "xo" "xp-1234567890-abcdefghijkl"),
    ("sk_" "live_abcdefghijkl0123", "sk_" "live_abcdefghijkl0123"),
    ("rk_" "live_abcdefghijkl0123", "rk_" "live_abcdefghijkl0123"),
    ("AIzaSyA-1234567890abcdefghijklmnopqrstu", "AIzaSyA-1234567890abcdefghijklmnopqrstu"),
    (f"{_fake('glpat-', 24)} - GitLab", _fake("glpat-", 24)),
    ("key AKIAABCDEFGHIJKLMNOP", "AKIAABCDEFGHIJKLMNOP"),
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAabc\n-----END RSA PRIVATE KEY-----", "MIIEowIBAAKCAQEAabc"),
    ("id_rsa -----BEGIN OPENSSH PRIVATE KEY----- b3BlbnNzaC1rZXktdjEAAAAA", "b3BlbnNzaC1rZXktdjEAAAAA"),
    ("card 4111 1111 1111 1111 expires", "4111 1111 1111 1111"),
    ("card 4111-1111-1111-1111", "4111-1111-1111-1111"),
    ("amex 3782 822463 10005", "822463 10005"),
    ("NIK 3171234567890001 - Form", "3171234567890001"),
    ("NIK: 3201010101010002", "3201010101010002"),
    ("PIN 482193", "482193"),
    ("PIN saya 482193", "482193"),
    ("my pin is: 4821", "4821"),
]


@pytest.mark.parametrize("text,secret", VENDOR)
def test_vendor_secrets_are_redacted(text, secret):
    s = Scrubber()
    out = s.scrub_text(text)
    assert secret not in out, out
    assert s.total() >= 1


@pytest.mark.parametrize(
    "text",
    [
        "Order 4111 1111 1111 1112 shipped",  # fails Luhn, not a card
        "pin the tab 2024 to the bar",
        "skip-this-sk-ant-short",
        "ghp_short",
        "Build 2026-11-27 12:00:00 finished",
        "Invoice 1234567890123456789012 paid",  # too long for a card or NIK
    ],
)
def test_vendor_rules_leave_ordinary_text(text):
    assert Scrubber().scrub_text(text) == text
