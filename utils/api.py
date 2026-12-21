"""YesWeHack API client, program summaries and extraction helpers."""

from __future__ import annotations

import sys
import time
from datetime import datetime, timezone
from typing import Any

import requests

API_BASE = "https://api.yeswehack.com"
USER_AGENT = "ywh-scope-extractor/1.0"


class YWHError(Exception):
    pass


class YWHClient:
    def __init__(self, delay: float = 0.5, timeout: int = 30):
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
                "Content-Type": "application/json",
            }
        )
        self.delay = delay
        self.timeout = timeout

    def _request(self, method: str, path: str, retries: int = 3, **kwargs) -> Any:
        url = f"{API_BASE}{path}"
        for attempt in range(1, retries + 1):
            try:
                resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
            except requests.RequestException as exc:
                if attempt == retries:
                    raise YWHError(f"{method} {path} failed: {exc}") from exc
                time.sleep(2 * attempt)
                continue

            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == retries:
                    raise YWHError(f"{method} {path} -> HTTP {resp.status_code}")
                wait = int(resp.headers.get("Retry-After", 2 * attempt * 2))
                print(f"  [!] HTTP {resp.status_code}, retrying in {wait}s...", file=sys.stderr)
                time.sleep(wait)
                continue

            if not resp.ok:
                raise YWHError(f"{method} {path} -> HTTP {resp.status_code}: {resp.text[:300]}")

            time.sleep(self.delay)
            return resp.json() if resp.content else {}
        raise YWHError(f"{method} {path} failed after {retries} attempts")

    def get(self, path: str, **kwargs) -> Any:
        return self._request("GET", path, **kwargs)

    def post(self, path: str, payload: dict) -> Any:
        return self._request("POST", path, json=payload, retries=1)

    def login_start(self, email: str, password: str) -> str | None:
        """Step 1 of login. Returns a totp_token if 2FA is required, else None (logged in)."""
        data = self.post("/login", {"email": email, "password": password})
        if data.get("token"):
            self.session.headers["Authorization"] = f"Bearer {data['token']}"
            return None
        if data.get("totp_token"):
            return data["totp_token"]
        raise YWHError("Login failed: no token returned (check credentials).")

    def login_totp(self, totp_token: str, code: str) -> None:
        """Step 2 of login when 2FA is enabled."""
        data = self.post("/account/totp", {"token": totp_token, "code": code.strip()})
        if not data.get("token"):
            raise YWHError("2FA failed: no token returned (wrong or expired code?).")
        self.session.headers["Authorization"] = f"Bearer {data['token']}"

    def login(self, email: str, password: str) -> None:
        """Interactive (terminal) login; prompts for the 2FA code when needed."""
        totp_token = self.login_start(email, password)
        if totp_token:
            self.login_totp(totp_token, input("2FA code: "))

    def use_token(self, candidates: list[str]) -> dict:
        """Try each bearer token candidate against /user; keep the first that works."""
        for token in candidates:
            self.session.headers["Authorization"] = f"Bearer {token}"
            try:
                resp = self.session.get(f"{API_BASE}/user", timeout=self.timeout)
            except requests.RequestException as exc:
                raise YWHError(f"Token check failed: {exc}") from exc
            if resp.ok:
                return resp.json()
        self.session.headers.pop("Authorization", None)
        raise YWHError("None of the provided tokens were accepted (expired or wrong value?).")

    def list_programs(self, per_page: int = 50) -> list[dict]:
        programs: list[dict] = []
        page = 1
        while True:
            data = self.get("/programs", params={"page": page, "resultsPerPage": per_page})
            items = data.get("items", [])
            programs.extend(items)
            pagination = data.get("pagination", {})
            nb_pages = pagination.get("nb_pages", 1)
            print(f"  page {page}/{nb_pages} ({len(programs)} programs)", file=sys.stderr)
            if page >= nb_pages or not items:
                break
            page += 1
        return programs

    def program_details(self, slug: str) -> dict:
        return self.get(f"/programs/{slug}")


REWARD_GRID_KEYS = (
    "reward_grid_default",
    "reward_grid_very_low",
    "reward_grid_low",
    "reward_grid_medium",
    "reward_grid_high",
    "reward_grid_critical",
)


def _scope_entry(s: dict) -> dict:
    return {
        "scope": s.get("scope"),
        "type": s.get("scope_type"),
        "type_name": s.get("scope_type_name"),
        "asset_value": s.get("asset_value"),
        "description": s.get("description") or None,
    }


def summarize(program: dict) -> dict:
    """Build a compact, readable summary next to the raw API data."""
    business_unit = program.get("business_unit") or {}
    return {
        "slug": program.get("slug"),
        "title": program.get("title"),
        "company": business_unit.get("name"),
        "url": f"https://yeswehack.com/programs/{program.get('slug')}",
        "public": program.get("public"),
        "type": program.get("type"),
        "status": program.get("status"),
        "disabled": program.get("disabled"),
        "vdp": program.get("vdp"),
        "bounty": program.get("bounty"),
        "bounty_reward_min": program.get("bounty_reward_min"),
        "bounty_reward_max": program.get("bounty_reward_max"),
        "reward_grids": {
            k: program[k]
            for k in REWARD_GRID_KEYS
            if isinstance(program.get(k), dict) and any(v is not None for v in program[k].values())
        },
        "reports_count": program.get("reports_count"),
        "scopes_count": program.get("scopes_count"),
        "average_first_response_time": program.get("average_first_response_time"),
        "last_update_at": program.get("last_update_at"),
        "stats": program.get("stats"),
        "program_metrics": program.get("program_metrics"),
        "tags": program.get("tags"),
        "required_user_agent": program.get("user_agent"),
        "vpn_active": program.get("vpn_active"),
        "restricted_ips": program.get("restricted_ips"),
        "rules": program.get("rules"),
        "in_scope": [_scope_entry(s) for s in program.get("scopes", []) or []],
        "out_of_scope": program.get("out_of_scope", []) or [],
        "qualifying_vulnerabilities": program.get("qualifying_vulnerability", []) or [],
        "non_qualifying_vulnerabilities": program.get("non_qualifying_vulnerability", []) or [],
    }


def extract_programs(
    client: YWHClient,
    slugs: list[str] | None = None,
    list_only: bool = False,
    include_raw: bool = True,
    log=lambda msg: print(msg, file=sys.stderr),
    on_progress=lambda done, total, slug: None,
    should_stop=lambda: False,
) -> list[dict]:
    if slugs:
        listing = [{"slug": s} for s in slugs]
    else:
        log("[*] Fetching program list...")
        listing = client.list_programs()

    results = []
    total = len(listing)
    for i, prog in enumerate(listing, 1):
        if should_stop():
            log("[!] Stopped by user.")
            break
        slug = prog.get("slug")
        on_progress(i - 1, total, slug)
        if list_only:
            data = prog
        else:
            log(f"[*] ({i}/{total}) {slug}")
            try:
                data = client.program_details(slug)
            except YWHError as exc:
                log(f"  [!] skipped {slug}: {exc}")
                continue
        entry = {"summary": summarize(data)}
        if include_raw:
            entry["raw"] = data
        results.append(entry)
    on_progress(total, total, None)
    return results


def build_output(results: list[dict]) -> dict:
    return {
        "extracted_at": datetime.now(timezone.utc).isoformat(),
        "program_count": len(results),
        "programs": results,
    }


def unique_scopes(results: list[dict]) -> list[str]:
    return sorted({
        s["scope"]
        for r in results
        for s in r["summary"]["in_scope"]
        if s.get("scope")
    })
