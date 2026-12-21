"""Load extractor exports and format program sections for the terminal."""

from __future__ import annotations

import json
import os
import sys
import textwrap
from pathlib import Path

ASSET_ORDER = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "VERY_LOW"]
GRID_LABELS = {
    "reward_grid_default": "Default",
    "reward_grid_very_low": "Asset: very low",
    "reward_grid_low": "Asset: low",
    "reward_grid_medium": "Asset: medium",
    "reward_grid_high": "Asset: high",
    "reward_grid_critical": "Asset: critical",
}
SEVERITIES = [("bounty_low", "Low"), ("bounty_medium", "Medium"), ("bounty_high", "High"), ("bounty_critical", "Critical")]

_COLOR = sys.stdout.isatty() and not os.getenv("NO_COLOR")
_CODES = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "blue": "34", "magenta": "35", "cyan": "36"}
ASSET_COLORS = {"CRITICAL": "red", "HIGH": "magenta", "MEDIUM": "yellow", "LOW": "blue", "VERY_LOW": "dim"}


def c(text, style: str) -> str:
    text = str(text)
    return f"\033[{_CODES[style]}m{text}\033[0m" if _COLOR and style in _CODES else text


def load_export(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not isinstance(data.get("programs"), list):
        raise ValueError(f"{path} is not an extractor export (missing 'programs').")
    return data


def money(v) -> str:
    return "-" if v is None or v == "" else f"€{v:,}"


def top_critical(s: dict):
    vals = [g.get("bounty_critical") for g in (s.get("reward_grids") or {}).values() if isinstance(g, dict)]
    vals = [v for v in vals if v is not None]
    return max(vals) if vals else None


def reward_range(s: dict) -> str:
    if not s.get("bounty"):
        return "VDP" if s.get("vdp") else "no bounty"
    return f"{money(s.get('bounty_reward_min'))} - {money(s.get('bounty_reward_max'))}"


def scope_count(s: dict) -> int:
    return s.get("scopes_count") or len(s.get("in_scope") or [])


def sort_programs(programs: list[dict]) -> list[dict]:
    return sorted(programs, key=lambda p: (-(p["summary"].get("bounty_reward_max") or -1),
                                           (p["summary"].get("title") or "").lower()))


def match_programs(programs: list[dict], query: str) -> list[dict]:
    q = query.lower().strip()
    if not q:
        return programs
    return [p for p in programs
            if q in " ".join(str(p["summary"].get(k) or "") for k in ("title", "company", "slug")).lower()]


def find_program(programs: list[dict], ref: str) -> dict | None:
    """Find a program by its --list number, exact slug/title, or a unique partial match."""
    q = ref.lower().strip()
    if q.isdigit():
        n = int(q)
        return programs[n - 1] if 1 <= n <= len(programs) else None
    for p in programs:
        if q in ((p["summary"].get("slug") or "").lower(), (p["summary"].get("title") or "").lower()):
            return p
    hits = match_programs(programs, q)
    return hits[0] if len(hits) == 1 else None


def find_scopes(programs: list[dict], query: str) -> list[tuple[dict, dict]]:
    q = query.lower().strip()
    return [(p, sc) for p in programs for sc in p["summary"].get("in_scope") or []
            if q in (sc.get("scope") or "").lower()]


def asset_label(v) -> str:
    v = v or "-"
    return c(f"{v:<9}", ASSET_COLORS.get(v, "dim"))


def _bullets(items) -> str:
    items = [str(i) for i in items or []]
    if not items:
        return c("  None listed", "dim")
    width = max(40, min(110, _term_width() - 4))
    return "\n".join(textwrap.fill(i, width, initial_indent="  - ", subsequent_indent="    ") for i in items)


def _term_width() -> int:
    import shutil
    return shutil.get_terminal_size((100, 20)).columns


def _heading(text: str) -> str:
    return "\n" + c(text.upper(), "cyan") + "\n"


def program_table(numbered: list[tuple[int, dict]]) -> str:
    width = _term_width()
    title_w = max(20, min(50, width - 46))
    lines = [c(f"{'#':>4}  {'Program':<{title_w}}  {'Rewards':<22}  {'Scopes':>6}", "dim")]
    for i, p in numbered:
        s = p["summary"]
        title = (s.get("title") or s.get("slug") or "?")
        if s.get("public") is False:
            title += " (private)"
        if len(title) > title_w:
            title = title[: title_w - 1] + "…"
        lines.append(f"{i:>4}  {title:<{title_w}}  {reward_range(s):<22}  {scope_count(s):>6}")
    return "\n".join(lines)


def section_overview(p: dict) -> str:
    s = p["summary"]
    st = s.get("stats") or {}
    rows = [
        ("Program", s.get("title")),
        ("Company", s.get("company")),
        ("Slug", s.get("slug")),
        ("URL", s.get("url")),
        ("Type", s.get("type")),
        ("Visibility", "public" if s.get("public") else "private" if s.get("public") is False else None),
        ("Rewards", reward_range(s)),
        ("Top critical payout", money(top_critical(s)) if top_critical(s) is not None else None),
        ("Scopes", scope_count(s)),
        ("Reports", s.get("reports_count")),
        ("Reports last 7 days", st.get("total_reports_last7_days")),
        ("Avg. first response (days)", st.get("average_first_time_response")),
        ("Last updated", (s.get("last_update_at") or "")[:10] or None),
        ("Required User-Agent", s.get("required_user_agent")),
        ("VPN required", None if s.get("vpn_active") is None else "yes" if s.get("vpn_active") else "no"),
        ("Tags", ", ".join(str(t.get("name", t)) if isinstance(t, dict) else str(t) for t in s.get("tags") or []) or None),
    ]
    rows = [(k, v) for k, v in rows if v not in (None, "")]
    w = max(len(k) for k, _ in rows)
    return _heading("Overview") + "\n".join(f"  {c(k.ljust(w), 'dim')}  {v}" for k, v in rows)


def section_rewards(p: dict) -> str:
    grids = (p["summary"].get("reward_grids") or {}).items()
    if not grids:
        return _heading("Reward grid") + c("  No reward grid (VDP or not disclosed).", "dim")
    lines = [c(f"  {'Grid':<18}" + "".join(f"{label:>12}" for _, label in SEVERITIES), "dim")]
    for key, g in grids:
        lines.append(f"  {GRID_LABELS.get(key, key):<18}" + "".join(f"{money(g.get(k)):>12}" for k, _ in SEVERITIES))
    return _heading("Reward grid") + "\n".join(lines)


def section_scopes(p: dict) -> str:
    scopes = sorted(p["summary"].get("in_scope") or [],
                    key=lambda x: ASSET_ORDER.index(x.get("asset_value")) if x.get("asset_value") in ASSET_ORDER else 99)
    head = _heading(f"In scope ({len(scopes)})")
    if not scopes:
        return head + c("  No scopes in this export (extracted with --list-only?).", "dim")
    lines = [c(f"  {'Value':<9}  {'Type':<26}  Target", "dim")]
    for x in scopes:
        lines.append(f"  {asset_label(x.get('asset_value'))}  {(x.get('type_name') or x.get('type') or '-')[:26]:<26}  {x.get('scope')}")
        if x.get("description"):
            lines.append(c(textwrap.indent(textwrap.fill(x["description"], 90), " " * 41), "dim"))
    return head + "\n".join(lines)


def section_targets(p: dict) -> str:
    return "\n".join(x["scope"] for x in p["summary"].get("in_scope") or [] if x.get("scope"))


def section_out_of_scope(p: dict) -> str:
    return _heading("Out of scope") + _bullets(p["summary"].get("out_of_scope"))


def section_qualifying(p: dict) -> str:
    return _heading("Qualifying vulnerabilities") + _bullets(p["summary"].get("qualifying_vulnerabilities"))


def section_non_qualifying(p: dict) -> str:
    return _heading("Non-qualifying vulnerabilities") + _bullets(p["summary"].get("non_qualifying_vulnerabilities"))


def section_rules(p: dict) -> str:
    rules = (p["summary"].get("rules") or "").strip()
    return _heading("Rules") + (rules or c("  No rules text.", "dim"))


def raw_keys(p: dict) -> list[str]:
    return sorted((p.get("raw") or p["summary"]).keys())


def section_raw(p: dict, key: str) -> str:
    source = p.get("raw") or p["summary"]
    if key not in source:
        raise KeyError(key)
    value = source[key]
    return value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False)


SECTIONS = {
    "overview": ("Overview", section_overview),
    "rewards": ("Reward grid", section_rewards),
    "scopes": ("In scope (table)", section_scopes),
    "targets": ("In scope (targets only, copy-friendly)", section_targets),
    "out-of-scope": ("Out of scope", section_out_of_scope),
    "qualifying": ("Qualifying vulnerabilities", section_qualifying),
    "non-qualifying": ("Non-qualifying vulnerabilities", section_non_qualifying),
    "rules": ("Rules", section_rules),
}
FULL_REPORT = ["overview", "rewards", "scopes", "out-of-scope", "qualifying", "non-qualifying", "rules"]
