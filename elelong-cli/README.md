# elelong-cli

[e-Lelong](https://elelong.kehakiman.gov.my/BidderWeb) — the Malaysian High Court's auction portal —
from the terminal and from Telegram, with the Proclamation of Sale (POS) PDF downloaded in one
command. Same layout as `bidnow-cli/`.

The site only answers Malaysian IPs; everything below was reverse-engineered from two HAR captures
of the real pages.

## The API, as reversed

| What | How |
|---|---|
| Session | `GET /BidderWeb/Home/Index` sets `ASP.NET_SessionId` and embeds `__RequestVerificationToken` |
| Search | `POST /BidderWeb/Home/SearchAuction` (form-encoded, `X-Requested-With: XMLHttpRequest`) → JSON `{auctions: [...], totalCount: n}` |
| Detail | `GET /BidderWeb/Home/Detail/{RowId}` → HTML; the POS document id sits in an inline script |
| POS file | `GET https://efs.kehakiman.gov.my/EFSWeb/DocDownloader.aspx?DocumentID={guid}` (`&Inline=true` for the in-page viewer) |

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
elelong show 99586              # detail card
elelong pos 99586 -o ./pos      # download the Proclamation of Sale
elelong lookups                 # every accepted filter value
```

`show` / `pos` accept either a `RowId` or a full `/Home/Detail/<id>` URL. `pos` tries the plain
document URL first and falls back to the `&Inline=true` viewer URL if the portal insists.

## Telegram bot

```bash
export ELELONG_TG_TOKEN=123456:ABC...
elelong-telegram
```

- any text → address search
- `/filter` → state / land use / tenure / price buttons, then **Cari**
- tapping a number opens the detail card; **📄 POS** sends the PDF as a document
- `/pos <id>` → POS straight from the chat
- `/watch cheras` → new listings and price drops pushed to the chat (`/watches`, `/unwatch <key>`)

Watches persist in `.elelong-watches.json`; polling interval defaults to 15 minutes
(`Bot(..., watch_interval=…)`).

## Layout

```
src/elelong_cli/
├── http.py     cookie jar, throttle, retries, gzip, binary download
├── forms.py    hidden fields, form action, select options, table rows
├── parse.py    RM amounts, Malay dates, dotnet /Date()/, detail page fields
├── client.py   token → search → detail → POS
├── cli.py      search / show / pos / lookups
└── tg/         api, store, ui, watch, bot
```

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
Ran 65 tests ... OK
```

Fixtures are trimmed copies of the captured pages (`tests/fixtures/`), with the session token and
registered owner names replaced.
