# lelongtips-cli

Search [lelongtips.com.my](https://www.lelongtips.com.my) auction listings from the terminal, and get
new-listing / price-drop alerts in Telegram.

LelongTips is server-rendered, so this parses HTML instead of calling a JSON API. Every selector was
written against real captures (see `tests/fixtures/`), and the test suite runs offline.

## Install

```bash
cd lelongtips-cli
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
```

## Login cookie (needed for real prices)

Anonymous visitors see masked prices (`RM1,42x,xxx`) and no street address. Log in, then copy the
`Cookie` request header:

1. Open the site in Chrome and sign in.
2. F12 → Network → click any request to `www.lelongtips.com.my`.
3. Copy the whole `Cookie:` value from Request Headers.

```bash
export LELONGTIPS_COOKIE='laravel_session=...; XSRF-TOKEN=...'
```

The cookie is read from the environment only; nothing is written to disk. Re-copy it when it expires.

## CLI

```bash
lelongtips lookups                                     # states, type ids, sort keys
lelongtips search --state Selangor --type Flat --max-price 200000
lelongtips search -s Selangor -t Condominium --min-price 300000 --max-price 500000 --sort bmv
lelongtips search --status past --state Perak -n 40
lelongtips search -k "Seri Kembangan" --json
lelongtips show 'https://www.lelongtips.com.my/property/<token>/<slug>'
lelongtips history 'https://www.lelongtips.com.my/property/<token>/<slug>'   # or an address keyword
```

`search` prints a table; `--json` and `--csv` are for piping. Detail pages need the token from a
search result, so `show` takes a URL (or a bare token), not a numeric id.

## Telegram bot

```bash
export TELEGRAM_BOT_TOKEN='123456:ABC...'
export LELONGTIPS_COOKIE='...'          # optional but recommended
lelongtips-telegram
```

Commands:

| Command | What it does |
|---|---|
| any text | keyword search |
| `/filter` | pick state / type / price / sort, then search |
| `/watch state=Selangor max=300000` | save the search and get alerts |
| `/watches`, `/unwatch ab12` | list / delete watches |
| `/show <url>` | open one listing |
| `/history <url or keyword>` | auction timeline rebuilt from past + upcoming searches |

Alerts fire on **new listings**, **price drops** and **rescheduled auction dates**. The poller runs
every `LELONGTIPS_POLL_SECONDS` (default 1800) and stores state in
`~/.cache/lelongtips-cli/watches.json`.

## What the site gates

| Data | Availability |
|---|---|
| Price, street address | needs a logged-in cookie |
| Plaintiff, auctioneer, venue, solicitor, defendant | premium account only (`Locked`) |
| Full past-auction history | premium only on the detail page; `lelongtips history` rebuilds it from public past searches instead |
| POS / Proclamation PDF | no direct download; the site only offers a "Request E-POS" form |

So this tool stops where the account stops. It does not submit the E-POS form, and it does not try to
get past Cloudflare: the site blocks datacenter IPs and its `robots.txt` disallows AI agents, so run
it from your own machine and keep the request rate low (the client waits 0.4 s between calls).

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
```
