"""Telegram bot that watches Freelancer.com and alerts you about fresh, low-competition jobs."""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv
from telegram import LinkPreviewOptions, Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes

from jobs import Filters, fetch_jobs, format_job, rejection_reason

BASE_DIR = Path(__file__).resolve().parent
STATE_FILE = BASE_DIR / "state.json"
FILTERS_FILE = BASE_DIR / "filters.json"
MAX_SEEN = 5000
MAX_ALERTS_PER_CHECK = 10

load_dotenv(BASE_DIR / ".env")
POLL_MINUTES = float(os.getenv("POLL_MINUTES", "5"))

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("job-alerts")


class State:
    """Subscribed chats, already-seen job ids and the pause flag, saved to a JSON file."""

    def __init__(self, path: Path):
        self.path = path
        data = json.loads(path.read_text()) if path.exists() else {}
        self.chats: set[int] = set(data.get("chats", []))
        self.seen: list[int] = data.get("seen", [])
        self.paused: bool = data.get("paused", False)
        self._seen_set = set(self.seen)

    def is_new(self, job_id: int) -> bool:
        return job_id not in self._seen_set

    def mark_seen(self, job_id: int) -> None:
        self.seen.append(job_id)
        self._seen_set.add(job_id)
        if len(self.seen) > MAX_SEEN:
            drop = self.seen[: len(self.seen) - MAX_SEEN]
            self.seen = self.seen[-MAX_SEEN:]
            self._seen_set.difference_update(drop)

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"chats": sorted(self.chats), "seen": self.seen, "paused": self.paused}))
        tmp.replace(self.path)


def filters_summary(f: Filters) -> str:
    return (
        "<b>Current filters</b>\n"
        f"Search: {', '.join(f.queries)}\n"
        f"Skills: {', '.join(f.skills)}\n"
        f"Max bids: {f.max_bids} · Posted within: {f.max_age_minutes} min\n"
        f"Min budget: ${f.min_fixed_usd:.0f} fixed / ${f.min_hourly_usd:.0f}/hr\n"
        f"Languages: {', '.join(f.languages) or 'any'}\n"
        f"Skipped if it mentions: {', '.join(f.exclude_words) or '—'}\n\n"
        "Edit <code>filters.json</code> to change them."
    )


async def check_jobs(context: ContextTypes.DEFAULT_TYPE) -> int:
    """Fetch jobs, alert subscribed chats about new matches. Returns how many were sent."""
    state: State = context.bot_data["state"]
    filters: Filters = context.bot_data["filters"]
    try:
        jobs = await fetch_jobs(context.bot_data["http"], filters)
    except httpx.HTTPError as exc:
        log.warning("Could not fetch jobs: %s", exc)
        return 0

    now = time.time()
    matches = []
    for job in jobs:
        if not state.is_new(job.id):
            continue
        # Every job is judged once: a rejected job only gets older and gathers
        # more bids, so it will never start matching later.
        state.mark_seen(job.id)
        if rejection_reason(job, filters, now) is None:
            matches.append(job)

    sent = 0
    if not state.paused:
        for job in matches[:MAX_ALERTS_PER_CHECK]:
            for chat_id in state.chats:
                await context.bot.send_message(
                    chat_id,
                    format_job(job, now),
                    parse_mode=ParseMode.HTML,
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
            sent += 1
    state.save()
    log.info("Checked %d jobs, %d new matches, %d sent", len(jobs), len(matches), sent)
    return sent


async def poll(context: ContextTypes.DEFAULT_TYPE) -> None:
    await check_jobs(context)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state: State = context.bot_data["state"]
    state.chats.add(update.effective_chat.id)
    state.save()
    await update.effective_message.reply_text(
        "✅ Subscribed. I check Freelancer every "
        f"{POLL_MINUTES:g} min and send fresh jobs that match your filters.\n\n"
        "/check – check right now\n/filters – show filters\n/pause – stop alerts\n/resume – start again\n\n"
        + filters_summary(context.bot_data["filters"]),
        parse_mode=ParseMode.HTML,
    )


async def check(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text("🔎 Checking…")
    sent = await check_jobs(context)
    if sent == 0:
        await update.effective_message.reply_text("No new matching jobs right now. I'll keep watching.")


async def show_filters(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        filters_summary(context.bot_data["filters"]), parse_mode=ParseMode.HTML
    )


async def pause(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.bot_data["state"].paused = True
    context.bot_data["state"].save()
    await update.effective_message.reply_text("⏸ Alerts paused. /resume to turn them back on.")


async def resume(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.bot_data["state"].paused = False
    context.bot_data["state"].save()
    await update.effective_message.reply_text("▶️ Alerts are on again.")


async def post_init(app: Application) -> None:
    app.bot_data["http"] = httpx.AsyncClient(headers={"User-Agent": "freelancer-job-alerts/1.0"})
    app.job_queue.run_repeating(poll, interval=POLL_MINUTES * 60, first=5)


async def post_shutdown(app: Application) -> None:
    await app.bot_data["http"].aclose()


def main() -> None:
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit("BOT_TOKEN is not set. Copy .env.example to .env and put your token there.")

    app = Application.builder().token(token).post_init(post_init).post_shutdown(post_shutdown).build()
    app.bot_data["state"] = State(STATE_FILE)
    app.bot_data["filters"] = Filters.load(FILTERS_FILE)
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(CommandHandler("check", check))
    app.add_handler(CommandHandler("filters", show_filters))
    app.add_handler(CommandHandler("pause", pause))
    app.add_handler(CommandHandler("resume", resume))

    log.info("Job alerts bot is running. Press Ctrl+C to stop.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
