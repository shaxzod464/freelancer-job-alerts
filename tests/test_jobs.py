from pathlib import Path

import pytest

from bot import State
from jobs import Filters, Job, format_job, rejection_reason

NOW = 1_800_000_000


def api_project(**overrides):
    p = {
        "id": 1,
        "title": "Fix my Python CSV script",
        "description": "The script stopped sending the daily email.",
        "seo_url": "python/Fix-my-Python-CSV-script",
        "type": "fixed",
        "budget": {"minimum": 30.0, "maximum": 250.0},
        "currency": {"code": "USD", "exchange_rate": 1.0},
        "bid_stats": {"bid_count": 3},
        "jobs": [{"name": "Python"}, {"name": "Data Processing"}],
        "language": "en",
        "time_submitted": NOW - 20 * 60,
    }
    p.update(overrides)
    return p


@pytest.fixture
def filters():
    return Filters(
        queries=["python"],
        skills=["python", "telegram"],
        exclude_words=["captcha", "betting"],
        max_bids=25,
        min_fixed_usd=30,
        min_hourly_usd=8,
        max_age_minutes=180,
    )


def test_good_job_passes(filters):
    assert rejection_reason(Job.from_api(api_project()), filters, NOW) is None


@pytest.mark.parametrize(
    "overrides, reason",
    [
        ({"bid_stats": {"bid_count": 40}}, "too many bids"),
        ({"time_submitted": NOW - 5 * 3600}, "too old"),
        ({"language": "id"}, "language"),
        ({"jobs": [{"name": "Logo Design"}]}, "skills"),
        ({"budget": {"minimum": 10.0, "maximum": 20.0}}, "budget too low"),
        ({"description": "Bot must solve the CAPTCHA automatically"}, "excluded word"),
    ],
)
def test_rejections(filters, overrides, reason):
    assert reason in rejection_reason(Job.from_api(api_project(**overrides)), filters, NOW)


def test_budget_converted_to_usd(filters):
    inr = api_project(budget={"minimum": 600.0, "maximum": 1500.0}, currency={"code": "INR", "exchange_rate": 0.0108})
    job = Job.from_api(inr)
    assert job.max_usd == pytest.approx(16.2)
    assert "budget too low" in rejection_reason(job, filters, NOW)


def test_hourly_uses_hourly_minimum(filters):
    job = Job.from_api(api_project(type="hourly", budget={"minimum": 8.0, "maximum": 15.0}))
    assert rejection_reason(job, filters, NOW) is None


def test_excluded_word_matches_whole_words_only(filters):
    job = Job.from_api(api_project(description="Process the betting-free sports data"))
    assert "excluded word" in rejection_reason(job, filters, NOW)
    job = Job.from_api(api_project(description="Parse alphabetting results"))  # not a whole word
    assert rejection_reason(job, filters, NOW) is None


def test_format_job_escapes_html_and_shows_local_currency():
    p = api_project(title="<Fix> & clean", budget={"minimum": 3000.0, "maximum": 6000.0},
                    currency={"code": "INR", "exchange_rate": 0.0108})
    text = format_job(Job.from_api(p), NOW)
    assert "&lt;Fix&gt; &amp; clean" in text
    assert "3,000–6,000 INR" in text and "≈ $32–65" in text
    assert "20 min ago" in text
    assert 'href="https://www.freelancer.com/projects/python/Fix-my-Python-CSV-script"' in text


def test_filters_file_loads():
    f = Filters.load(Path(__file__).resolve().parent.parent / "filters.json")
    assert f.queries and f.skills and f.max_bids > 0


def test_state_round_trip_and_seen_cap(tmp_path, monkeypatch):
    monkeypatch.setattr("bot.MAX_SEEN", 3)
    s = State(tmp_path / "state.json")
    s.chats.add(42)
    for i in range(5):
        s.mark_seen(i)
    s.save()
    s2 = State(tmp_path / "state.json")
    assert s2.chats == {42}
    assert s2.seen == [2, 3, 4]
    assert s2.is_new(0) and not s2.is_new(4)
