"""Fetch new Freelancer.com projects and decide which ones are worth a bid.

Pure filtering/formatting logic lives here so it can be tested without
Telegram or the network.
"""
from __future__ import annotations

import html
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

API_URL = "https://www.freelancer.com/api/projects/0.1/projects/active/"
PROJECT_URL = "https://www.freelancer.com/projects/{seo_url}"


@dataclass
class Filters:
    queries: list[str]
    skills: list[str]  # at least one project skill must contain one of these
    exclude_words: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=lambda: ["en"])
    max_bids: int = 25
    min_fixed_usd: float = 30
    min_hourly_usd: float = 8
    max_age_minutes: int = 180

    @classmethod
    def load(cls, path: str | Path) -> "Filters":
        return cls(**json.loads(Path(path).read_text(encoding="utf-8")))


@dataclass
class Job:
    id: int
    title: str
    description: str
    url: str
    type: str  # "fixed" or "hourly"
    min_usd: float
    max_usd: float
    currency: str
    min_local: float
    max_local: float
    bids: int
    skills: list[str]
    language: str
    submitted: int  # unix time

    @classmethod
    def from_api(cls, p: dict) -> "Job":
        budget = p.get("budget") or {}
        cur = p.get("currency") or {}
        rate = float(cur.get("exchange_rate") or 1)
        lo = float(budget.get("minimum") or 0)
        hi = float(budget.get("maximum") or lo)
        return cls(
            id=int(p["id"]),
            title=p.get("title", "").strip(),
            description=(p.get("description") or p.get("preview_description") or "").strip(),
            url=PROJECT_URL.format(seo_url=p.get("seo_url", "")),
            type=p.get("type", "fixed"),
            min_usd=lo * rate,
            max_usd=hi * rate,
            currency=cur.get("code", "USD"),
            min_local=lo,
            max_local=hi,
            bids=int((p.get("bid_stats") or {}).get("bid_count") or 0),
            skills=[j.get("name", "") for j in p.get("jobs") or []],
            language=p.get("language") or "en",
            submitted=int(p.get("time_submitted") or p.get("submitdate") or 0),
        )


def rejection_reason(job: Job, f: Filters, now: float | None = None) -> str | None:
    """None if the job passes every filter, otherwise a short reason."""
    now = time.time() if now is None else now
    if job.bids > f.max_bids:
        return f"too many bids ({job.bids})"
    if (now - job.submitted) / 60 > f.max_age_minutes:
        return "too old"
    if f.languages and job.language not in f.languages:
        return f"language {job.language}"
    wanted = [s.lower() for s in f.skills]
    if wanted and not any(w in s.lower() for s in job.skills for w in wanted):
        return "skills don't match"
    minimum = f.min_hourly_usd if job.type == "hourly" else f.min_fixed_usd
    if job.max_usd < minimum:
        return f"budget too low (${job.max_usd:.0f})"
    text = f"{job.title}\n{job.description}".lower()
    for word in f.exclude_words:
        if re.search(rf"\b{re.escape(word.lower())}\b", text):
            return f"excluded word: {word}"
    return None


async def fetch_jobs(client: httpx.AsyncClient, f: Filters, per_query: int = 50) -> list[Job]:
    """All active projects for the configured queries, newest first, without duplicates."""
    found: dict[int, Job] = {}
    for query in f.queries:
        params = {
            "query": query,
            "limit": per_query,
            "sort_field": "submitdate",
            "job_details": "true",
            "full_description": "true",
            "compact": "true",
        }
        resp = await client.get(API_URL, params=params, timeout=20)
        resp.raise_for_status()
        for p in resp.json().get("result", {}).get("projects", []):
            job = Job.from_api(p)
            found[job.id] = job
    return sorted(found.values(), key=lambda j: j.submitted, reverse=True)


def _budget(job: Job) -> str:
    suffix = "/hr" if job.type == "hourly" else ""
    if job.currency == "USD":
        return f"${job.min_local:,.0f}–{job.max_local:,.0f}{suffix}"
    return (
        f"{job.min_local:,.0f}–{job.max_local:,.0f} {job.currency}{suffix}"
        f" (≈ ${job.min_usd:,.0f}–{job.max_usd:,.0f})"
    )


def format_job(job: Job, now: float | None = None, max_desc: int = 350) -> str:
    """Telegram HTML message for one job."""
    now = time.time() if now is None else now
    age = max(0, int((now - job.submitted) / 60))
    age_text = f"{age} min ago" if age < 60 else f"{age // 60} h {age % 60} min ago"
    desc = job.description.replace("\n", " ")
    if len(desc) > max_desc:
        desc = desc[:max_desc].rsplit(" ", 1)[0] + "…"
    return "\n".join(
        [
            f"🆕 <b>{html.escape(job.title)}</b>",
            f"💵 {html.escape(_budget(job))} · 🙋 {job.bids} bids · ⏱ {age_text}",
            f"🧩 {html.escape(', '.join(job.skills[:5]))}",
            "",
            html.escape(desc),
            "",
            f'<a href="{html.escape(job.url)}">Open on Freelancer →</a>',
        ]
    )
