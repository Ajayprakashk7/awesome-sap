#!/usr/bin/env python3
"""Check the curated README's local structure; optionally audit approved SAP URLs.

The default is deterministic and network-free. Online checking is an explicit
maintainer action; it reports reachability, not the correctness of documentation.
This deliberately targets the simple Markdown format used by this list, not all
CommonMark syntax.
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parent
SAP_HOSTS = frozenset({
    "help.sap.com", "support.sap.com", "learning.sap.com",
    "developers.sap.com", "community.sap.com", "www.sap.com",
})
LINK = re.compile(r"\]\(([^()\s]+)\)|<img\b[^>]*\bsrc=[\"']([^\"']+)[\"']", re.I)
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")


def without_code(text: str) -> str:
    """Ignore fenced examples, which may intentionally show invalid links."""
    output = []
    fence = None
    for line in text.splitlines():
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = (marker[0], len(marker))
            elif marker[0] == fence[0] and len(marker) >= fence[1]:
                fence = None
            continue
        if fence is None:
            output.append(line)
    return "\n".join(output)


def anchors(text: str) -> set[str]:
    seen = Counter()
    result = set()
    for line in text.splitlines():
        match = HEADING.match(line)
        if not match:
            continue
        heading = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", match.group(1))
        heading = re.sub(r"[^\w\s-]", "", heading.strip().lower())
        slug = re.sub(r"\s", "-", heading)
        serial = seen[slug]
        seen[slug] += 1
        result.add(slug if not serial else f"{slug}-{serial}")
    return result


def find_links(text: str) -> list[str]:
    return [a or b for a, b in LINK.findall(without_code(text))]


def validate(text: str, base: Path) -> tuple[list[str], list[str]]:
    clean = without_code(text)
    headings = anchors(clean)
    errors = []
    external = []
    for bad in re.findall(r"\[web:\d+\]", clean, flags=re.I):
        errors.append(f"Unresolved citation marker: {bad}")
    for link in find_links(clean):
        try:
            parsed = urlsplit(link)
            if parsed.scheme or parsed.netloc:
                if parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username or parsed.password:
                    errors.append(f"Unsupported external link: {link}")
                else:
                    external.append(link)
                continue
            if not parsed.path:
                if parsed.fragment and unquote(parsed.fragment) not in headings:
                    errors.append(f"Missing README heading: {link}")
                continue
            target = (base / unquote(parsed.path)).resolve()
            if not target.is_relative_to(base.resolve()):
                errors.append(f"Local reference leaves repository: {link}")
            elif not target.exists():
                errors.append(f"Missing local reference: {link}")
        except (OSError, ValueError):
            errors.append(f"Invalid reference: {link}")
    return sorted(set(errors)), sorted(set(external))


def allowed(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        return (parsed.scheme == "https" and parsed.hostname in SAP_HOSTS
                and not parsed.username and not parsed.password
                and parsed.port in (None, 443))
    except ValueError:
        return False


class ApprovedRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl):
            raise HTTPError(req.full_url, code, "Redirect outside approved SAP URLs", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def probe(url: str, opener=None) -> str:
    """Probe only predefined SAP HTTPS hosts, without credentials or body fetch."""
    if not allowed(url):
        return "not-checked"
    opener = opener or build_opener(ApprovedRedirects())
    headers = {"User-Agent": "Awesome-SAP-link-audit/1.0"}
    for method in ("HEAD", "GET"):
        try:
            with opener.open(Request(url, headers=headers, method=method), timeout=10) as response:
                return "reachable" if 200 <= response.status < 400 else "review"
        except HTTPError as exc:
            # Not all docs servers support HEAD. Confirm normally permanent
            # failures with GET before classifying them.
            if method == "HEAD" and exc.code in (400, 401, 403, 404, 405, 410, 501):
                continue
            if exc.code in (404, 410):
                return "not-found"
            if exc.code in (401, 403):
                return "access-restricted"
            if exc.code == 429 or 500 <= exc.code < 600:
                return "temporary"
            return "review"
        except (URLError, TimeoutError, OSError):
            return "temporary"
    return "review"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online-sap", action="store_true", help="Explicitly probe approved SAP HTTPS hosts")
    args = parser.parse_args(argv)
    errors, links = validate((ROOT / "README.md").read_text(encoding="utf-8"), ROOT)
    for error in errors:
        print(error)
    print(f"Static README check: {len(errors)} error(s); {len(links)} distinct external URLs.")
    if not args.online_sap:
        print("External URLs were not fetched by the static check.")
    else:
        result = Counter()
        for url in links:
            status = probe(url)
            result[status] += 1
            if status not in ("reachable", "not-checked"):
                print(f"{status}: {url}")
        for status, count in sorted(result.items()):
            print(f"{status}: {count}")
        # Only permanent failures confirmed on approved public hosts fail this
        # optional probe; temporary and restricted results need manual review.
        if result["not-found"]:
            return 1
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
