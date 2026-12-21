#!/usr/bin/env python3
"""
YesWeHack scope extractor.

    python run.py                          # open the web UI (default)
    python run.py ui --port 9000 --no-open
    python run.py extract                  # headless: all programs -> ywh_programs.json
    python run.py extract -p some-slug     # only specific program(s), repeatable
    python run.py extract --browser        # log in via a console snippet in your browser
    python run.py extract --token eyJ...   # use an existing bearer token
    python run.py extract --scopes-txt scopes.txt --no-raw

In terminal mode you are asked for your email, password and 2FA code
unless you pass --browser or --token.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys

from utils.api import YWHClient, YWHError, build_output, extract_programs, unique_scopes


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Extract YesWeHack programs, scopes and rewards.")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-o", "--output", default="ywh_programs.json", help="Output JSON file")
    common.add_argument("--delay", type=float, default=0.5, help="Seconds between API requests (default 0.5)")

    sub = p.add_subparsers(dest="command")

    ui = sub.add_parser("ui", parents=[common], help="Open the local web UI (default)")
    ui.add_argument("--port", type=int, default=8765, help="Port on 127.0.0.1 (default 8765, 0 = random)")
    ui.add_argument("--no-open", action="store_true", help="Don't open the browser automatically")

    ex = sub.add_parser("extract", parents=[common], help="Run the extraction in the terminal")
    ex.add_argument("-p", "--program", action="append", metavar="SLUG",
                    help="Only extract this program slug (repeatable)")
    ex.add_argument("--list-only", action="store_true",
                    help="Only fetch the program list (no per-program details/scopes)")
    ex.add_argument("--no-raw", action="store_true", help="Omit the raw API payload from output")
    ex.add_argument("--scopes-txt", metavar="FILE", help="Also write every in-scope target to FILE")
    auth = ex.add_mutually_exclusive_group()
    auth.add_argument("--browser", action="store_true",
                      help="Grab the session token from your logged-in browser via a console snippet")
    auth.add_argument("--token", help="Use this bearer token instead of logging in")

    if not argv or argv[0] not in {"ui", "extract", "-h", "--help"}:
        argv = ["ui", *argv]
    return p.parse_args(argv)


def run_ui(args: argparse.Namespace) -> int:
    from utils.ui_server import serve
    return serve(port=args.port, output=args.output, delay=args.delay, open_browser=not args.no_open)


def run_extract(args: argparse.Namespace) -> int:
    client = YWHClient(delay=args.delay)

    try:
        if args.browser or args.token:
            if args.browser:
                from utils.browser_auth import get_browser_tokens
                candidates = get_browser_tokens()
            else:
                candidates = [args.token]
            print("[*] Checking token...", file=sys.stderr)
            user = client.use_token(candidates)
            print(f"[+] Authenticated as {user.get('username', '?')}.", file=sys.stderr)
        else:
            if not sys.stdin.isatty():
                print("[-] No terminal to prompt for credentials: use --browser or --token.", file=sys.stderr)
                return 1
            email = input("YesWeHack email: ").strip()
            password = getpass.getpass("YesWeHack password: ")
            print("[*] Logging in...", file=sys.stderr)
            client.login(email, password)
            print("[+] Logged in.", file=sys.stderr)

        results = extract_programs(client, args.program, list_only=args.list_only, include_raw=not args.no_raw)
    except (YWHError, TimeoutError) as exc:
        print(f"[-] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n[!] Interrupted.", file=sys.stderr)
        return 130

    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump(build_output(results), fh, indent=2, ensure_ascii=False)
    print(f"[+] Wrote {len(results)} programs to {args.output}", file=sys.stderr)

    if args.scopes_txt:
        targets = unique_scopes(results)
        with open(args.scopes_txt, "w", encoding="utf-8") as fh:
            fh.write("\n".join(targets) + "\n")
        print(f"[+] Wrote {len(targets)} unique in-scope targets to {args.scopes_txt}", file=sys.stderr)
    return 0


def main() -> int:
    args = parse_args(sys.argv[1:])
    return run_extract(args) if args.command == "extract" else run_ui(args)


if __name__ == "__main__":
    sys.exit(main())
