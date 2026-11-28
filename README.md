# Freelancer Job Alerts Bot

A Telegram bot that watches **Freelancer.com** and messages you the moment a fresh job matches your skills, before it collects dozens of competing bids.

On busy categories a good job can get 100+ bids within a few hours. Bidding in the first hour makes a big difference, and this bot does the watching for you.

Built with Python, `python-telegram-bot` and `httpx`, using Freelancer's public projects API (no login needed).

## How it works

Every few minutes (default 5) the bot:

1. Searches active projects for your keywords (`python`, `telegram bot`, `web scraping`...).
2. Keeps only jobs that pass **all** filters:
   - posted recently (default: last 3 hours)
   - few bids so far (default: 25 or fewer)
   - at least one matching skill
   - budget above your minimum, converted to USD (fixed and hourly separately)
   - in a language you work in
   - none of your "skip" words (e.g. `captcha`, `bypass`, `betting`): a simple guard against spammy or shady jobs
3. Sends each new match once, with title, budget, bid count, age, skills, a short description and a link.

Example alert:

```
🆕 Fix my Python CSV script
💵 $30–250 · 🙋 3 bids · ⏱ 20 min ago
🧩 Python, Data Processing

The script stopped sending the daily email...

Open on Freelancer →
```

## Commands

| Command | What it does |
|---|---|
| `/start` | Subscribe this chat and show the filters |
| `/check` | Check right now |
| `/filters` | Show the current filters |
| `/pause`, `/resume` | Stop or restart alerts |

## Filters

Edit [`filters.json`](filters.json) and restart the bot:

```json
{
  "queries": ["python", "telegram bot", "web scraping"],
  "skills": ["python", "scripting", "telegram", "automation"],
  "exclude_words": ["captcha", "bypass", "betting"],
  "languages": ["en"],
  "max_bids": 25,
  "min_fixed_usd": 30,
  "min_hourly_usd": 8,
  "max_age_minutes": 180
}
```

## Run it yourself

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Install and configure:

   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   cp .env.example .env   # then put your token in BOT_TOKEN
   ```

3. Start it and send `/start` to your bot:

   ```bash
   .venv/bin/python bot.py
   ```

`POLL_MINUTES` in `.env` sets how often it checks (default 5).

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

## Project structure

```
bot.py        Telegram commands, polling schedule, saved state (subscribers, seen jobs)
jobs.py       Freelancer API client, filters and message formatting (no Telegram code)
filters.json  Your search settings
tests/        pytest tests for filters, formatting and state
```

## Notes

- Each job is judged once and remembered in `state.json`, so you never get the same alert twice.
- At most 10 alerts are sent per check, so a backlog never floods the chat.
- The bot only reads public job listings. It never bids or posts anything for you.
