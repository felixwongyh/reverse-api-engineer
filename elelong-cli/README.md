# elelong-cli

[e-Lelong](https://elelong.kehakiman.gov.my/BidderWeb) (Malaysian courts auction portal) from the
terminal, and alerts in Telegram — same shape as `bidnow-cli/`.

## Status: foundation ready, parsers pending a capture

The portal resolves publicly (`103.8.147.104`) but only answers Malaysian IPs: from outside the
country TCP 443/80 simply time out, for `curl` and for a headless browser alike. So the listing and
detail parsers cannot be written against the live site from here.

What **is** implemented and tested:

| Piece | What it does |
|---|---|
| `http.py` | session with a real cookie jar, throttling, retries, gzip; `get` / `post_form` |
| `forms.py` | WebForms plumbing: hidden fields, form action, `<select>` options, table rows, postback payloads |
| `parse.py` | value helpers: `RM` amounts, Malay dates (`5 Mac 2027`, `22 Dis 2026`), text clean-up |
| `client.py` | `fetch`, `page_info` (title, form action, hidden fields, selects, table count), `dump` |
| `cli.py` | `elelong check`, `elelong dump`, `elelong lookups` |

BidderWeb is ASP.NET WebForms, so every search is a `POST` carrying `__VIEWSTATE` /
`__EVENTVALIDATION` back to the server. That is why the session and postback layer came first: it is
the part that does not depend on the markup.

## Run it from a Malaysian connection

```bash
cd elelong-cli
python3 -m venv .venv && . .venv/bin/activate
pip install -e .

elelong check                 # reachable? what does the home page contain?
elelong dump -o home.html     # save the HTML
```

`elelong check` prints something like:

```json
{
  "url": "https://elelong.kehakiman.gov.my/BidderWeb/",
  "title": "...",
  "action": "./Default.aspx",
  "hidden": ["__EVENTVALIDATION", "__VIEWSTATE", "__VIEWSTATEGENERATOR"],
  "selects": ["ddlNegeri", "ddlDaerah"],
  "tables": 1,
  "bytes": 48213
}
```

That output, plus the HTML, is exactly what the parsers need.

## What to capture to finish the parsers

Two HAR files are enough (Chrome: F12 → Network → right-click → *Save all as HAR with content*):

1. **`search.har`** — run a search on the portal (any state, e.g. Selangor), stay on the results page.
2. **`detail.har`** — click into one listing and open its POS document, so the HAR contains the
   `Proclamation of Sale` download request.

With those I can fill in `parse.py` (listing rows + detail fields), `client.py`
(`search`, `detail`, `pos`), then the CLI table output and the Telegram bot, mirroring
`bidnow-cli/`.

## Why the POS part matters here

On e-Lelong the Proclamation of Sale is public for every listing, so unlike
`lelongtips-cli/` there is no paywall to work around: the PDF is a normal download that the browser
makes with the session cookie. Once the request shape is captured, `elelong pos <id> -o ./pos`
should be a straight file download.

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
```
