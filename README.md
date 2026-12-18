# Job tracker

Small Flask app for tracking job applications. Paste a link, screenshot or description;
Claude extracts and scores it. n8n feeds in job alerts and application emails. CV drafts
need approval, and the app never applies or sends anything.

Tracker data, CV content and keys live in `data/` and `.env`, which are not in this repo.

## Settings

Everything personal is in `.env` (see `.env.example`) and the data folder. Left out, each setting
keeps the original owner's behaviour, so an existing `.env` needs no change.

## A second tracker for someone else

One checkout can run several trackers: each gets its own data folder, `.env`, port and systemd
unit (`job-tracker-<name>`), and `deploy.sh` restarts them all.

1. Make the data folder and an `.env` with `JOB_TRACKER_DATA`, `PORT`, `ALLOWED_EMAIL`, their own
   `ANTHROPIC_API_KEY` and `INGEST_TOKEN`, and usually `NTFY_URL=` and `CV_RULES=`.
2. A unit like the main one, with `EnvironmentFile=` pointing at that `.env`.
3. A tunnel hostname to `http://127.0.0.1:<PORT>` behind Cloudflare Access for that one email.
4. They open the page, upload their CV under **CV source**, check it, Save, then Preview PDF.
   Without `fonts/` in the data folder the PDF uses DejaVu Serif.
