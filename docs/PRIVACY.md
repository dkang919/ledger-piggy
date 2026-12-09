# Privacy and security

Ledger Piggy is built so that your financial data never leaves your computer.

## What stays on your computer

- `statements/`: the files you download from your bank and broker.
- `data/`: the database (`ledger.duckdb`), your settings, daily backups, and the optional Slack webhook file.

Both folders are in `.gitignore`. Never commit them, and never put a static page built from your own
data online (it contains every transaction).

## The server

- Listens on `127.0.0.1` only: other devices on your network cannot reach it.
- Refuses requests whose `Host` is not `localhost` / `127.0.0.1`, so a web page cannot reach it through
  DNS rebinding.
- Does not log requests, amounts or merchants. Errors are logged by type only.
- Statements are read by code (regular expressions), not by AI, and checked against their totals.

## What goes out to the internet

| To | What is sent | When |
|---|---|---|
| Yahoo Finance | ticker symbols you hold and a date range | at most once an hour, for prices |
| Bank of Canada (Valet API) | a start date | at most once an hour, for USD/CAD |
| Your Slack (optional) | a 6-digit login code; a one-line monthly reminder with no amounts | only if you set up the webhook |

No amounts, merchants, account names or balances are sent anywhere. There is no telemetry.

## Optional: a second step before the screen opens

If `data/slack_webhook.txt` contains a Slack Incoming Webhook URL, the app sends a 6-digit code to that
channel when the screen opens and asks for it. Codes last 5 minutes; 5 wrong tries need a new code; the
session lasts 12 hours and locks after 15 minutes without activity.

This protects the screen, not the files. Anyone who can open your user account can open `data/`
directly. Use disk encryption (BitLocker, FileVault) and lock your computer when you step away. Turn off
message previews for that Slack channel on your lock screen.

Treat the webhook URL like a password: anyone with it can post to your channel.

## Optional: local AI

"Ask Piggy" talks only to Ollama on `127.0.0.1`. Models whose name ends in `-cloud` run on Ollama's
servers, so the app refuses them. Questions and answers are not saved. See [LOCAL_AI.md](LOCAL_AI.md).

## Sharing screenshots

Use the demo (`python tools/make_demo.py --serve`, or the web demo): everything in it is made up.

## Not advice

The app shows facts from your own records and a few "what if" calculations with numbers you type in.
It does not give investment or tax advice.
