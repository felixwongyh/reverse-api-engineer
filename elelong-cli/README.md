# elelong-cli

[e-Lelong](https://elelong.kehakiman.gov.my/BidderWeb) — the Malaysian High Court's auction portal —
from the terminal and from Telegram, with the Proclamation of Sale (POS) PDF downloaded in one
command. Same layout as `bidnow-cli/`.

The portal is **closed nightly, 20:00–06:00 Malaysian time** (`Dari 8.00 malam hingga 6.00 pagi`),
and refuses connections from outside Malaysia. Everything below was reverse-engineered from two HAR
captures of the real pages; `elelong check` tells you which of the two is biting.

## The API, as reversed

| What | How |
|---|---|
| Session | `GET /BidderWeb/Home/Index` sets `ASP.NET_SessionId` and embeds `__RequestVerificationToken` |
| Search | `POST /BidderWeb/Home/SearchAuction` (form-encoded, `X-Requested-With: XMLHttpRequest`) → JSON `{auctions: [...], totalCount: n}` |
| Detail | `GET /BidderWeb/Home/Detail/{RowId}` → HTML; the POS document id sits in an inline script |
| POS file | `GET https://efs.kehakiman.gov.my/EFSWeb/DocDownloader.aspx?DocumentID={guid}` (`&Inline=true` for the in-page viewer) |
| Photos | same `DocDownloader` endpoint, the guids used as `<img src>` on the detail page |

Search body:

```
__RequestVerificationToken=<from Home/Index>&state=0&priceRange=0&landUsed=0
&restrictionInInterest=0&tenure=0&auctionDate=&propertyAddress=cheras&pageIndex=0&pageSize=20
```

Filter codes, read off the dropdown markup:

| Filter | Values |
|---|---|
| `state` | 0 all · 2 WP KL · 4 Putrajaya · 5 Johor · 6 Kedah · 7 Kelantan · 8 Melaka · 9 N. Sembilan · 10 Pahang · 11 P. Pinang · 12 Perak · 13 Perlis · 16 Selangor · 17 Terengganu |
| `priceRange` | 0 all · 500000 (≤500k) · 1000000 (500k–1m) · 10000000 (1m–10m) · 10000001 (>10m) |
| `landUsed` | 0 all · 1 Agriculture · 2 Building · 3 Commercial · 4 Residential · 5 Others |
| `restrictionInInterest` | 0 all · 1 Bumiputera Lot · 2 Malay Reserved Land · 3 Others |
| `tenure` | 0 all · 1 Freehold · 2 Leasehold |
| `auctionDate` | `dd/mm/yyyy` |
| `pageIndex` | 0-based |

An auction object carries `RowId`, `CaseNumber`, `ReservedPrice`, `AuctionDate` (Microsoft
`/Date(ms)/`), `DepositPercentage`, `MinimumBid`, `CourtName`, `Status`, `AttachmentPath`, and a
`Properties[]` array with `PostalAddress`, `PropertyType`, `Tenure`, `BuiltUp`, `LandArea`,
`LandAreaM2`, `TitleNumber`, `LotNumber`, `Mukim`, `District`, `BankName`, `RegisterOwner`.

The detail page repeats the auction fields in HTML and adds `Deposit (Refundable)` plus the POS
document id. Careful: the property photos use the *same* endpoint, so the POS is the only
`DocDownloader` link carrying `&Inline=true`:

```js
$('#dwAndViewPos').on('click', ... 'https://efs.kehakiman.gov.my/EFSWeb/DocDownloader.aspx?DocumentID=…&Inline=true')
```

## Check before anything else

```bash
elelong check
```

```
Malaysia time: 2027-01-01 09:12
home page: ok, 41,880 bytes, session token found
search: ok, 8 result(s) for 'cheras'
  first: #99316 · RM660,000 · No. 33, Jalan Damai Perdana 7/1D, …
```

If it fails, the banner says whether it is the nightly shutdown window or a network problem.

## Install

```bash
cd elelong-cli
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
```

## CLI

```bash
elelong search -s Selangor -k cheras
```

```
page 1/1 · 10 auction(s)
ID       AUCTION          PRICE        DEP   STATE            TYPE           ADDRESS
------------------------------------------------------------------------------------
99316    2027-01-05T09:00 RM660,000    10%   Selangor         Terrace        No. 33, Jalan Damai Perdana 7/1D, Bandar Damai Perdana, 4320
99343    2027-01-05T09:00 RM211,500    10%   Selangor         Apartment      Unit No. 2-08-09, Block 2, Pangsapuri Cheras Utama, Jalan CU
99586    2027-01-07T09:00 RM480,000    10%   Selangor         Terrace        No. 38, Jalan Damai Perdana 3/3A, Bandar Damai Perdana Chera
```

Other flags: `--range <=500k|500k-1m|1m-10m|>10m`, `--land-use`, `--tenure`, `--restriction`,
`--date dd/mm/yyyy`, `-p/--page`, `-n/--page-size`, `--all` (walk pages), `--json`, `--csv`.

```bash
elelong show 99586                          # detail card (court, bank, owner included)
elelong pos 99586 -o ./pos                  # download the Proclamation of Sale
elelong pos 99316 99586 100235 -o ./pos     # several at once
elelong photos 99586 -o ./photos            # property photos
elelong export -s Selangor --range "<=500k" -o ./selangor-cheap   # csv + json + every POS
elelong lookups                             # every accepted filter value
```

Photos come from `ImageFile` in the search JSON — one image per auction, and the only field that is
scoped to that auction. The detail page is a fallback: its **Other Auctions** sidebar renders five
other listings with thumbnails on the same `DocDownloader` endpoint, so scraping every `<img>` there
returns other people's properties. `photos -v` prints where each file came from (`search ImageFile`
or `detail page`).

`show` / `pos` / `photos` accept either a `RowId` or a full `/Home/Detail/<id>` URL. Files are named
after the listing (`99586 - Perisytiharan Jualan (20201222) +@001.pdf`, `99586-1.jpg`) so a whole
folder can be filled without overwriting anything. `pos` tries the plain document URL first and
falls back to the `&Inline=true` viewer URL if the portal insists.

### Smoke test with three real listings

```bash
elelong show 99316      # terrace, Bandar Damai Perdana, RM660,000
elelong show 99586      # terrace, same taman, RM480,000
elelong show 100235     # terrace, Taman Sri Cheras, RM690,000
elelong pos 99316 99586 100235 -o ./pos
elelong photos 99586 -o ./photos
```

Each `show` should print a POS link, `pos` three PDFs, and `photos` one JPEG per listing (these
listings each have a single photo — if you get five, the sidebar is leaking in again).

### Export a whole search

```bash
elelong export -s Selangor -k cheras -o ./cheras
```

```
8 listing(s) → cheras/listings.csv
[1/8] #99316 pos 99316 - Perisytiharan Jualan (20201222) +@001.pdf
[2/8] #99343 pos 99343 - Perisytiharan Jualan (20201222) +@001.pdf
...
POS: 8 new, 0 already there, 0 failed → cheras
```

```
cheras/
├── listings.csv      id, date, price, deposit, state, type, tenure, address, case number, url
├── listings.json     the same plus every field the search returned
├── pos/              one PDF per listing
└── photos/           only with --photos
```

`--no-pos` keeps just the index, `--photos` adds the images, `--dry-run` stops after the index, and a
re-run skips files that are already there, so it can be scheduled.

## Telegram bot

### Windows: double-click `start-bot.bat`

1. Double-click `start-bot.bat` once. It copies `bot.env.example` to `bot.env` and opens Notepad.
2. Paste your token after `TELEGRAM_BOT_TOKEN=` (get it from [@BotFather](https://t.me/BotFather) with
   `/newbot`), save, close Notepad.
3. Double-click `start-bot.bat` again. The window stays open and shows the log; Ctrl+C stops it.

`bot.env` is git-ignored and never read by anything but the launcher, which turns each `KEY=VALUE`
line into an environment variable before starting the bot. The code itself only ever reads
`TELEGRAM_BOT_TOKEN` from the environment.

| key | default | meaning |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | — | **required**, the bot token |
| `ELELONG_WATCH_INTERVAL` | `15` | minutes between watch checks |
| `ELELONG_STATE` | `.elelong-watches.json` | where watches are stored |
| `ELELONG_POLL_TIMEOUT` | `30` | long-poll timeout in seconds |
| `ELELONG_COOKIE` | — | only if the portal starts asking for a cookie |

Run `start-bot.bat --check` from a command prompt to print the loaded configuration with the token
masked — the quickest way to see whether the file was picked up.

The launcher looks for `.venv\Scripts\python.exe`, then `venv\…`, then `python` on `PATH`, then the
`py` launcher, and puts `src` on `PYTHONPATH` so no `pip install` is needed.

### Any platform

```bash
export TELEGRAM_BOT_TOKEN=123456:ABC...
elelong-telegram
```

The bot speaks Chinese; data values stay as the portal gives them.

- any text → address search
- `/filter` → 州属 / 土地用途 / 地契 / 价格 buttons, then **🔍 搜索**
- tapping a number opens the detail card; **📄 拍卖公告 POS** sends the PDF, **📷 照片** sends the
  photos as an album (up to 10)
- `/photos <id>` sends that listing's own photos; more than ten arrive as several albums
- `/pos <id>` → the PDF straight from the chat
- `/watch cheras` → new listings and price drops pushed to the chat (`/watches`, `/unwatch <key>`)

Watches persist in `.elelong-watches.json`; polling interval defaults to 15 minutes
(`Bot(..., watch_interval=…)`). The bot notices the nightly shutdown and stops polling until 06:05 MYT
instead of hammering a dead host, and backs off exponentially if Telegram itself errors.

## Layout

```
src/elelong_cli/
├── http.py     cookie jar, throttle, retries, gzip, binary download
├── forms.py    hidden fields, form action, select options, table rows
├── parse.py    RM amounts, Malay dates, dotnet /Date()/, detail page fields
├── start-bot.bat, bot.env.example   Windows double-click launcher and its config template
├── client.py   token → search → detail → POS → photos
├── cli.py      search / show / pos / lookups
└── tg/         api (incl. photo albums), store, ui, watch, bot
```

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
Ran 102 tests ... OK
```

Fixtures are trimmed copies of the captured pages (`tests/fixtures/`), with the session token and
registered owner names replaced.
