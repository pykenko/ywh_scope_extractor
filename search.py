#!/usr/bin/env python3
"""
Browse an extractor export (ywh_programs.json) in the terminal.

    python search.py                              # interactive: pick a program, then what to read
    python search.py -f other_export.json
    python search.py --list                       # list all programs
    python search.py --find example.com           # which program owns a target
    python search.py -p doctolib                  # full report for one program
    python search.py -p doctolib -s scopes -s rules
    python search.py -p doctolib -s targets > targets.txt
    python search.py -p doctolib --raw scopes     # any field from the raw API data
"""

from __future__ import annotations

import argparse
import shutil
import sys
import textwrap

from utils.data import (
    FULL_REPORT, SECTIONS, c, find_program, find_scopes, load_export, match_programs,
    program_table, raw_keys, section_raw, sort_programs, asset_label,
)

MENU = [(str(i), key) for i, key in enumerate(SECTIONS, 1)]


def ask(prompt: str) -> str:
    try:
        return input(c(prompt, "bold")).strip()
    except EOFError:
        print()
        raise KeyboardInterrupt


def pause():
    ask("\n[Enter] to continue ")


def program_menu(p: dict):
    s = p["summary"]
    while True:
        print("\n" + c(f"== {s.get('title') or s.get('slug')} ", "green") + c(f"({s.get('company') or '-'})", "dim"))
        for num, key in MENU:
            print(f"  [{num}] {SECTIONS[key][0]}")
        print("  [r] Raw API field")
        print("  [a] Everything")
        print("  [b] Back")
        choice = ask("What do you want to read? (e.g. 3 or 3,5) ").lower()
        if choice in ("b", ""):
            return
        if choice == "a":
            print("\n".join(SECTIONS[k][1](p) for k in FULL_REPORT))
            pause()
            continue
        if choice == "r":
            raw_menu(p)
            continue
        picked = [dict(MENU).get(x.strip()) for x in choice.split(",")]
        if not all(picked):
            print(c("Unknown option.", "red"))
            continue
        print("\n".join(SECTIONS[k][1](p) for k in picked))
        pause()


def raw_menu(p: dict):
    keys = raw_keys(p)
    if not p.get("raw"):
        print(c("This export has no raw data (--no-raw); showing summary fields instead.", "yellow"))
    print("\n" + textwrap.fill("  ".join(keys), shutil.get_terminal_size((100, 20)).columns - 2))
    key = ask("Field name (Enter to go back): ")
    if not key:
        return
    try:
        print(section_raw(p, key))
    except KeyError:
        matches = [k for k in keys if key.lower() in k.lower()]
        print(c(f"No field '{key}'." + (f" Did you mean: {', '.join(matches)}?" if matches else ""), "red"))
    pause()


def pick_program(programs: list[dict], title: str):
    query = ""
    while True:
        shown = match_programs(programs, query)
        print("\n" + c(title + (f' matching "{query}"' if query else ""), "cyan") + c(f"  ({len(shown)})", "dim"))
        if shown:
            print(program_table(shown))
        else:
            print(c("  No programs match.", "dim"))
        choice = ask("\nNumber to open, text to filter, Enter to go back: ")
        if not choice:
            return
        if choice.isdigit() and 1 <= int(choice) <= len(shown):
            program_menu(shown[int(choice) - 1])
        else:
            query = choice


def scope_search(programs: list[dict]):
    query = ask("Target to find (e.g. api.example.com): ")
    if not query:
        return
    hits = find_scopes(programs, query)
    if not hits:
        print(c(f'No in-scope target contains "{query}".', "dim"))
        return pause()
    print(c(f"\n{'#':>4}  {'Value':<9}  {'Program':<34}  Target", "dim"))
    for i, (p, sc) in enumerate(hits, 1):
        title = (p["summary"].get("title") or "?")[:34]
        print(f"{i:>4}  {asset_label(sc.get('asset_value'))}  {title:<34}  {sc.get('scope')}")
    choice = ask("\nNumber to open its program, Enter to go back: ")
    if choice.isdigit() and 1 <= int(choice) <= len(hits):
        program_menu(hits[int(choice) - 1][0])


def interactive(data: dict, path: str):
    programs = sort_programs(data["programs"])
    when = (data.get("extracted_at") or "")[:16].replace("T", " ")
    while True:
        print("\n" + c("YWH program search", "green") + c(f"  {len(programs)} programs from {path}"
                                                          + (f", extracted {when} UTC" if when else ""), "dim"))
        print("  [1] List programs\n  [2] Search programs\n  [3] Find a scope target\n  [q] Quit")
        choice = ask("> ").lower()
        if choice == "1":
            pick_program(programs, "Programs")
        elif choice == "2":
            q = ask("Search title, company or slug: ")
            if q:
                hits = match_programs(programs, q)
                if len(hits) == 1:
                    program_menu(hits[0])
                else:
                    pick_program(hits, f'Results for "{q}"')
        elif choice == "3":
            scope_search(programs)
        elif choice in ("q", "quit", "exit"):
            return


def main() -> int:
    ap = argparse.ArgumentParser(description="Browse a YesWeHack extractor export.")
    ap.add_argument("-f", "--file", default="ywh_programs.json", help="Export to read (default ywh_programs.json)")
    ap.add_argument("--list", action="store_true", help="List all programs and exit")
    ap.add_argument("--find", metavar="TARGET", help="Show which programs have an in-scope target containing TARGET")
    ap.add_argument("-p", "--program", metavar="SLUG", help="Program slug or title to print")
    ap.add_argument("-s", "--section", action="append", choices=list(SECTIONS),
                    help="Section(s) to print for --program (default: everything)")
    ap.add_argument("--raw", metavar="FIELD", help="Print one raw API field for --program")
    args = ap.parse_args()

    try:
        data = load_export(args.file)
    except FileNotFoundError:
        print(f"[-] {args.file} not found. Run `python run.py` (or `python run.py extract`) first,"
              " or pass -f path/to/export.json.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"[-] {exc}", file=sys.stderr)
        return 1
    programs = sort_programs(data["programs"])

    if args.list:
        print(program_table(programs))
        return 0

    if args.find:
        hits = find_scopes(programs, args.find)
        for p, sc in hits:
            print(f"{asset_label(sc.get('asset_value'))}  {p['summary'].get('slug')}  {sc.get('scope')}")
        return 0 if hits else 1

    if args.program:
        p = find_program(programs, args.program)
        if not p:
            hits = match_programs(programs, args.program)
            print(f"[-] No single program matches '{args.program}'.", file=sys.stderr)
            if hits:
                print("    Candidates: " + ", ".join(h["summary"]["slug"] for h in hits[:15]), file=sys.stderr)
            return 1
        if args.raw:
            try:
                print(section_raw(p, args.raw))
            except KeyError:
                print(f"[-] No field '{args.raw}'. Available: {', '.join(raw_keys(p))}", file=sys.stderr)
                return 1
            return 0
        print("\n".join(SECTIONS[k][1](p) for k in (args.section or FULL_REPORT)))
        return 0

    if not sys.stdin.isatty():
        print("[-] Interactive mode needs a terminal. Use --list, --find or -p.", file=sys.stderr)
        return 1
    try:
        interactive(data, args.file)
    except KeyboardInterrupt:
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
