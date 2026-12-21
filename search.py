#!/usr/bin/env python3
"""
Browse an extractor export (ywh_programs.json) from the command line.

    python search.py --list                        # numbered list of all programs
    python search.py --search swiss                # only programs matching text (same numbers)
    python search.py -p 3                          # full report for program #3 from --list
    python search.py -p 3 -s rewards -s scopes     # only some sections
    python search.py -p doctolib -s targets > targets.txt
    python search.py -p 3 --fields                 # list raw API field names
    python search.py -p 3 --raw user_agent         # print one raw API field
    python search.py --find example.com            # which programs have a matching in-scope target
    python search.py -f other_export.json --list
"""

from __future__ import annotations

import argparse
import shutil
import sys
import textwrap

from utils.data import (
    FULL_REPORT, SECTIONS, asset_label, c, find_program, find_scopes, load_export,
    match_programs, program_table, raw_keys, section_raw, sort_programs,
)


def parse_args() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Browse a YesWeHack extractor export.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="sections for -s: " + ", ".join(SECTIONS),
    )
    ap.add_argument("-f", "--file", default="ywh_programs.json", help="Export to read (default ywh_programs.json)")
    ap.add_argument("-l", "--list", action="store_true", help="List all programs with their numbers")
    ap.add_argument("--search", metavar="TEXT", help="List programs whose title, company or slug contains TEXT")
    ap.add_argument("--find", metavar="TARGET", help="Show programs with an in-scope target containing TARGET")
    ap.add_argument("-p", "--program", metavar="N|SLUG",
                    help="Program to show: its number from --list, its slug, or its title")
    ap.add_argument("-s", "--section", action="append", choices=list(SECTIONS), metavar="SECTION",
                    help="Section to show for --program (repeatable, default: everything)")
    ap.add_argument("--fields", action="store_true", help="List the raw API field names for --program")
    ap.add_argument("--raw", metavar="FIELD", help="Print one raw API field for --program")
    return ap


def numbered(all_programs: list[dict], subset: list[dict]) -> list[tuple[int, dict]]:
    index = {id(p): i for i, p in enumerate(all_programs, 1)}
    return [(index[id(p)], p) for p in subset]


def main() -> int:
    ap = parse_args()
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

    if args.program:
        p = find_program(programs, args.program)
        if not p:
            print(f"[-] No single program matches '{args.program}'.", file=sys.stderr)
            hits = match_programs(programs, args.program)
            if hits:
                print(program_table(numbered(programs, hits)), file=sys.stderr)
            return 1
        if args.fields:
            width = shutil.get_terminal_size((100, 20)).columns
            print(textwrap.fill("  ".join(raw_keys(p)), width))
            return 0
        if args.raw:
            try:
                print(section_raw(p, args.raw))
            except KeyError:
                print(f"[-] No field '{args.raw}'. Use --fields to see them all.", file=sys.stderr)
                return 1
            return 0
        print("\n".join(SECTIONS[k][1](p) for k in (args.section or FULL_REPORT)))
        return 0

    if args.find:
        hits = find_scopes(programs, args.find)
        if not hits:
            print(f"[-] No in-scope target contains '{args.find}'.", file=sys.stderr)
            return 1
        nums = numbered(programs, [p for p, _ in hits])
        print(c(f"{'#':>4}  {'Value':<9}  {'Program':<34}  Target", "dim"))
        for (n, p), (_, sc) in zip(nums, hits):
            print(f"{n:>4}  {asset_label(sc.get('asset_value'))}  {(p['summary'].get('title') or '?')[:34]:<34}"
                  f"  {sc.get('scope')}")
        return 0

    if args.search is not None:
        hits = match_programs(programs, args.search)
        if not hits:
            print(f"[-] No program matches '{args.search}'.", file=sys.stderr)
            return 1
        print(program_table(numbered(programs, hits)))
        return 0

    if args.section or args.fields or args.raw:
        ap.error("-s, --fields and --raw need -p/--program")

    print(program_table(numbered(programs, programs)))
    if not args.list:
        print(c("\nShow a program with: python search.py -p <#> [-s rewards -s scopes ...]   (--help for more)", "dim"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
