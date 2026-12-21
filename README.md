# YWH Scope Extractor

Export every [YesWeHack](https://yeswehack.com) program your account can access (public programs and private invitations) with its scopes, reward grids, stats and rules, to JSON. Use it from a local web UI or from the terminal.

## Features

- **Three ways to log in:** email and password (with 2FA), your existing browser session through a DevTools console snippet, or a bearer token.
- **Program details:** in-scope and out-of-scope assets, asset values, reward grids by severity, the min/max bounty, report stats, qualifying and non-qualifying vulnerabilities, rules, the required User-Agent and VPN requirements.
- **Local web UI:** search, filter and sort programs, open a detail panel for each one, and copy scopes in one click.
- **Exports:** full JSON (summary plus the raw API data), a scopes CSV, or a plain scopes `.txt` to feed into recon tools.
- **Light dependencies:** only `requests`. The UI is a single HTML file served by Python's standard library.

## Installation

Requires Python 3.9+.

```bash
git clone <this-repo-url>
cd ywh_scope_extractor
pip install -r requirements.txt
```

## Usage

### Web UI (default)

```bash
python run.py
```

This opens `http://127.0.0.1:8765` in your browser. Log in, click **Start extraction**, then browse the results. Each extraction is also saved to `ywh_programs.json`. To view an earlier export without logging in, use **Open JSON**.

| Option | Description |
| --- | --- |
| `--port PORT` | Port on 127.0.0.1 (default `8765`, `0` = random) |
| `--no-open` | Don't open the browser automatically |
| `-o, --output FILE` | Where extractions are saved (default `ywh_programs.json`) |
| `--delay SECONDS` | Pause between API requests (default `0.5`) |

### Terminal

```bash
python run.py extract                               # prompts for email, password, 2FA
python run.py extract --browser                     # log in with your browser session
python run.py extract --token eyJ...                # use an existing bearer token
python run.py extract -p program-a -p program-b     # only specific programs
python run.py extract --no-raw --scopes-txt scopes.txt
```

| Option | Description |
| --- | --- |
| `-p, --program SLUG` | Only extract this program slug (repeatable) |
| `--list-only` | Only fetch the program list (faster, no scopes) |
| `--no-raw` | Omit the raw API payload from the output |
| `--scopes-txt FILE` | Also write every unique in-scope target to `FILE` |
| `--browser` | Log in with a console snippet in your browser |
| `--token TOKEN` | Use this bearer token instead of logging in |
| `-o, --output FILE` | Output JSON file (default `ywh_programs.json`) |
| `--delay SECONDS` | Pause between API requests (default `0.5`) |

## Logging in with your browser session

This is useful if you sign in with SSO or would rather not type your password into another tool.

1. Log in at yeswehack.com.
2. In the UI, open the **Browser session** tab and click **Generate snippet**. In the terminal, run `python run.py extract --browser` instead.
3. On yeswehack.com, open DevTools (F12), go to **Console**, and paste the snippet. Chrome may ask you to type `allow pasting` first.
4. A small tab opens and confirms the login. The extractor continues on its own.

yeswehack.com's Content Security Policy blocks `fetch` calls to localhost, so the snippet opens a local tab instead and passes the token in the URL fragment (`#...`). Browsers never send the fragment over the network. The local server accepts a token only if it carries the random code built into that run's snippet.

If the popup is blocked, the snippet copies the token to your clipboard. Paste it into the terminal, or into the UI's **Token** tab.

If no token is found, copy the `Authorization: Bearer ...` header from any `api.yeswehack.com` request in the DevTools **Network** tab and use it as a token.

## Output format

```jsonc
{
  "extracted_at": "2026-12-21T16:20:00+00:00",
  "program_count": 49,
  "programs": [
    {
      "summary": {
        "slug": "example-program",
        "title": "Example Program",
        "company": "Example Corp",
        "url": "https://yeswehack.com/programs/example-program",
        "public": true,
        "bounty": true,
        "bounty_reward_min": 50,
        "bounty_reward_max": 15000,
        "reward_grids": {
          "reward_grid_default": { "bounty_low": 50, "bounty_medium": 200, "bounty_high": 1500, "bounty_critical": 10000 }
        },
        "in_scope": [
          { "scope": "https://app.example.com", "type": "web-application", "type_name": "Web application", "asset_value": "CRITICAL" }
        ],
        "out_of_scope": ["..."],
        "qualifying_vulnerabilities": ["..."],
        "non_qualifying_vulnerabilities": ["..."],
        "required_user_agent": "...",
        "stats": { "total_reports": 863, "total_reports_last7_days": 4 },
        "rules": "..."
      },
      "raw": { "...": "full /programs/{slug} API response" }
    }
  ]
}
```

## Security

- The UI server listens only on `127.0.0.1`.
- Every UI API call requires a random key created for each run, and requests with an unexpected `Host` header are rejected. Other websites can't drive the server or read your data, including through DNS rebinding.
- Your password and token are kept only in memory, for the current run, and are sent only to `api.yeswehack.com`.
- Program content is rendered as plain text, and CSV exports are protected against formula injection.

## Project structure

```
run.py                 entry point (UI and terminal modes)
utils/
  api.py               YesWeHack API client, login, summaries, extraction
  browser_auth.py      console snippet and browser-token receiver
  ui_server.py         local web UI server
  ui/index.html        web interface
```

## Disclaimer

This is an unofficial tool, not affiliated with YesWeHack. Use it only with your own account and in line with YesWeHack's terms of use and each program's rules. Private program details are confidential. Don't share exports that contain them.
