#!/usr/bin/env python3
"""tiny-a11y command line.

    python -m tiny_a11y_cli page.html
    python -m tiny_a11y_cli page.html --personas keyboard,screen_reader
    python -m tiny_a11y_cli page.html --json
    python -m tiny_a11y_cli https://example.com          # fetches over http
    python -m tiny_a11y_cli page.html --fail-on serious # gate for CI

Exit codes:
    0  nothing at or above --fail-on was found
    1  something at or above --fail-on was found
    2  the file could not be read
"""

import argparse
import json
import os
import sys
import urllib.request

from tiny_a11y import (
    Severity,
    audit_file,
    audit_html,
    format_report,
    persona_ids,
)


def _fetch(url: str, timeout: int = 30) -> str:
    request = urllib.request.Request(
        url, headers={"User-Agent": "tiny-a11y/0.1 (+https://github.com/hussain-alsaibai/tiny-a11y)"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        charset = response.headers.get_content_charset() or "utf-8"
    return raw.decode(charset, errors="replace")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="tiny-a11y",
        description="Accessibility checks driven by personas, not by rule ids.",
    )
    parser.add_argument("target", help="an HTML file, or an http(s) URL")
    parser.add_argument(
        "--personas",
        default="",
        help="comma-separated persona ids to audit (default: all)",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument(
        "--fail-on",
        default=Severity.BLOCKER,
        choices=list(Severity.ORDER),
        help="lowest severity that makes the exit code non-zero (default: blocker)",
    )
    parser.add_argument("--timeout", type=int, default=30, help="fetch timeout in seconds")
    args = parser.parse_args(argv)

    personas = [p.strip() for p in args.personas.split(",") if p.strip()] or None
    if personas:
        unknown = [p for p in personas if p not in persona_ids()]
        if unknown:
            parser.error(
                f"unknown persona(s): {', '.join(unknown)}; "
                f"known: {', '.join(persona_ids())}"
            )

    if args.target.startswith(("http://", "https://")):
        try:
            content = _fetch(args.target, timeout=args.timeout)
        except Exception as exc:
            print(f"tiny-a11y: could not fetch {args.target}: {exc}", file=sys.stderr)
            return 2
        result = audit_html(content, personas=personas, source_name=args.target)
    else:
        if not os.path.isfile(args.target):
            print(f"tiny-a11y: no such file: {args.target}", file=sys.stderr)
            return 2
        result = audit_file(args.target, personas=personas)

    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(format_report(result))

    threshold = Severity.rank(args.fail_on)
    for finding in result.findings:
        if Severity.rank(finding.severity) <= threshold:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
