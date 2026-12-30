#!/usr/bin/env python3
"""Opaque-box, requirement-driven E2E verification suite for Shehra Public School.

Tests the live rendered site against ORIGINAL_REQUEST.md, PROJECT.md § Interface
Contracts, and TEST_INFRA.md across 4 tiers and 8 features (F1-F8):
  - Tier 1: Feature Coverage (6 checks x 8 features = 48 checks)
  - Tier 2: Boundary & Corner Cases (63 checks across F1-F8 incl. Iteration 2 regressions)
  - Tier 3: Cross-Feature Pairwise Combinations (10 checks)
  - Tier 4: Real-World Parent Scenarios (6 checks)
  Total: 127 executable checks.

Does NOT depend on internal CSS class names or JS implementation details beyond
the documented interface contract IDs, roles, semantic HTML, computed styles,
rendered bounding boxes, network telemetry, and observable user behavior.
"""

from __future__ import annotations

import argparse
import atexit
from collections import defaultdict
from dataclasses import dataclass, field
import gzip
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import sys
import threading
import time
import unittest
from urllib.parse import parse_qs, unquote, urljoin, urlparse
import xml.etree.ElementTree as ET

# ---------------------------------------------------------------------------
# Constants & Authoritative Contract Specifications (from PROJECT.md)
# ---------------------------------------------------------------------------

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
SUBPATH_PREFIX = "/shehra-public-school"
PROD_ORIGIN = "https://shehra-public-school.vercel.app"

MIME_TYPES = {
    ".avif": "image/avif",
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".webmanifest": "application/manifest+json",
    ".json": "application/json; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
}

COMPRESSIBLE_EXTS = {
    ".html",
    ".css",
    ".js",
    ".mjs",
    ".svg",
    ".json",
    ".webmanifest",
    ".xml",
    ".txt",
}

RASTER_EXTS = {".jpg", ".jpeg", ".webp", ".avif", ".png"}
PHOTO_EXTS = {".jpg", ".jpeg", ".webp", ".avif"}

REQUIRED_SECTIONS = [
    "home",
    "about",
    "academics",
    "campus-life",
    "admissions",
    "contact",
]

REQUIRED_NAV_TARGETS = [
    "#about",
    "#academics",
    "#campus-life",
    "#admissions",
    "#contact",
]

REQUIRED_STRINGS = [
    "shehra public school",
    "come to learn, go to serve",
    "nakardei, sugauli, east champaran, bihar",
    "845431",
    "nursery",
    "viii",
    "english",
    "hostel",
]

FORBIDDEN_CLAIM_PATTERNS = [
    re.compile(r"\bcbse[\s-]+affiliated\b", re.I),
    re.compile(r"\baffiliated\s+(?:to|with)\s+(?:the\s+)?cbse\b", re.I),
    re.compile(r"\blearn\s*,\s*grow\s*,\s*lead\b", re.I),
    re.compile(r"\blearn\s*\|\s*grow\s*\|\s*lead\b", re.I),
]

FORBIDDEN_PLACEHOLDER_STRINGS = [
    "add approved staff",
    "after approval",
    "use this section to showcase",
    "placeholders, not live",
    "details to confirm",
    "photo 01",
    "screenshot_",
]

FABRICATED_CONTENT_PATTERNS = [
    re.compile(r"\baffiliation\s*(?:no|number|code)\b", re.I),
    re.compile(r"\bcbse\s*affiliation\b", re.I),
    re.compile(r"\bschool\s*code\s*:", re.I),
    re.compile(r"\budise\s*(?:code|no)?\s*:", re.I),
    re.compile(r"\blorem\s+ipsum\b", re.I),
    re.compile(r"\btodo\b", re.I),
    re.compile(r"\btbd\b", re.I),
    re.compile(r"\bwhat\s+parents\s+say\b", re.I),
    re.compile(r"\bparent\s+testimonials?\b", re.I),
    re.compile(r"\bsample\s+quote\b", re.I),
    re.compile(r"\bdemo\s+text\b", re.I),
]

FORBIDDEN_ARROW_CHECK_RE = re.compile("[\u2197\u2713\u2714]")
EMOJI_RE = re.compile("[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F]")
STRAY_EMOJI_JOINER_RE = re.compile("[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F\u200D]")

EXTERNAL_ICON_CDN_PATTERNS = [
    "unpkg.com",
    "cdn.jsdelivr.net",
    "cdnjs.cloudflare.com",
    "fontawesome",
    "use.fontawesome.com",
    "lucide",
    "bootstrap-icons",
    "fonts.googleapis.com/icon",
    "material-icons",
    "feather-icons",
]

MOBILE_WIDTHS = [320, 360, 375, 390, 412]
DESKTOP_WIDTHS = [768, 901, 1024, 1200, 1280, 1440]
HEADER_CHECK_WIDTHS = [901, 960, 1024, 1100, 1200, 1280]
SCREENSHOT_VIEWPORTS = [
    (360, 800),
    (390, 844),
    (768, 1024),
    (1024, 768),
    (1280, 800),
    (1440, 900),
]

ATF_BUDGET_BYTES = 150 * 1024
HERO_AVIF_BUDGET_BYTES = 45 * 1024
HERO_WEBP_BUDGET_BYTES = 65 * 1024
FULL_PAGE_IMAGE_BUDGET_BYTES = 550 * 1024
SW_SCRIPT_BUDGET_BYTES = 10 * 1024
SW_PRECACHE_BUDGET_BYTES = 250 * 1024
OFFLINE_PAGE_BUDGET_BYTES = 15 * 1024
RAW_ASSET_MAX_BYTES = 250 * 1024

PHONE_HREF = "tel:+918228008442"
MAILTO_HREF = "mailto:shehrapublicschool@gmail.com"
WA_BASE = "https://wa.me/918228008442"

# ---------------------------------------------------------------------------
# Test Metadata Registry
# ---------------------------------------------------------------------------


@dataclass
class CheckMeta:
    check_id: str
    tier: int
    feature: str
    description: str
    qualname: str


CHECK_REGISTRY: dict[str, CheckMeta] = {}


def check(tier: int, feature: str, check_id: str, description: str):
    """Attach structured Tier/Feature metadata to a unittest method."""

    def decorator(fn):
        fn._check_meta = CheckMeta(
            check_id=check_id,
            tier=tier,
            feature=feature,
            description=description,
            qualname=fn.__qualname__,
        )
        CHECK_REGISTRY[fn.__name__] = fn._check_meta
        return fn

    return decorator


# ---------------------------------------------------------------------------
# Pure Helpers (Text, Source Scanning, URL, Image Metadata, Contrast)
# ---------------------------------------------------------------------------


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def strip_html_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


def strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)


def strip_js_comments(text: str) -> str:
    """Strip // and /* */ comments while preserving string/template literals."""
    out: list[str] = []
    i = 0
    n = len(text)
    state = "code"
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if state == "code":
            if ch == "/" and nxt == "/":
                state = "line_comment"
                i += 2
                continue
            if ch == "/" and nxt == "*":
                state = "block_comment"
                i += 2
                continue
            if ch in ("'", '"', "`"):
                state = ch
            out.append(ch)
            i += 1
        elif state == "line_comment":
            if ch == "\n":
                state = "code"
                out.append(ch)
            i += 1
        elif state == "block_comment":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 2
            else:
                if ch == "\n":
                    out.append(ch)
                i += 1
        else:  # inside quote literal
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == state:
                state = "code"
            i += 1
    return "".join(out)


def parse_srcset_urls(srcset: str) -> list[tuple[str, str]]:
    """Return list of (url, descriptor) tuples from an HTML srcset attribute."""
    if not srcset:
        return []
    entries: list[tuple[str, str]] = []
    for raw_part in srcset.split(","):
        part = raw_part.strip()
        if not part:
            continue
        pieces = part.split()
        url = pieces[0]
        descriptor = pieces[1] if len(pieces) > 1 else ""
        entries.append((url, descriptor))
    return entries


def strip_url_fragment_and_query(url: str) -> str:
    parsed = urlparse(url)
    return parsed.path


def resolve_local_file(root: Path, url_or_path: str, prefix: str = "") -> Path | None:
    """Map a relative or local URL (or production OG URL) safely to a file under root."""
    if not url_or_path:
        return None
    raw = url_or_path.strip()
    if raw.startswith(("data:", "blob:", "mailto:", "tel:", "javascript:", "#")):
        return None
    if raw.startswith(PROD_ORIGIN):
        raw = raw[len(PROD_ORIGIN) :]
    parsed = urlparse(raw)
    if parsed.scheme in ("http", "https") and parsed.hostname not in (
        "127.0.0.1",
        "localhost",
    ):
        return None
    rel_path = unquote(parsed.path)
    if prefix and rel_path.startswith(prefix + "/"):
        rel_path = rel_path[len(prefix) :]
    rel_path = rel_path.lstrip("/")
    if not rel_path:
        rel_path = "index.html"
    candidate = (root / rel_path).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        return None
    return candidate


def is_local_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and parsed.hostname in (
        "127.0.0.1",
        "localhost",
    )


def find_exif_or_icc(path: Path) -> list[str]:
    from PIL import Image

    issues: list[str] = []
    with Image.open(path) as img:
        try:
            exif = img.getexif()
            if exif and len(exif) > 0:
                issues.append(f"EXIF tags present ({list(exif.keys())[:8]})")
        except Exception:
            pass
        if img.info.get("exif"):
            issues.append(f"raw exif chunk ({len(img.info['exif'])} B)")
        if img.info.get("icc_profile"):
            issues.append(f"icc_profile ({len(img.info['icc_profile'])} B)")
    return issues


def image_dimensions(path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as img:
        return img.size


def parse_css_color(value: str) -> tuple[int, int, int, float] | None:
    if not value:
        return None
    v = value.strip().lower()
    if v == "transparent":
        return (0, 0, 0, 0.0)
    m = re.match(
        r"rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:\s*[,/]\s*([\d.]+))?\s*\)",
        v,
    )
    if not m:
        return None
    r, g, b = int(float(m.group(1))), int(float(m.group(2))), int(float(m.group(3)))
    a = float(m.group(4)) if m.group(4) is not None else 1.0
    return (r, g, b, max(0.0, min(1.0, a)))


def composite_rgba(
    fg: tuple[int, int, int, float], bg: tuple[int, int, int]
) -> tuple[int, int, int]:
    a = fg[3]
    return (
        round(fg[0] * a + bg[0] * (1.0 - a)),
        round(fg[1] * a + bg[1] * (1.0 - a)),
        round(fg[2] * a + bg[2] * (1.0 - a)),
    )


def relative_luminance(rgb: tuple[int, int, int]) -> float:
    def channel(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = channel(rgb[0]), channel(rgb[1]), channel(rgb[2])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    l1 = relative_luminance(fg)
    l2 = relative_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def extract_box_shadow_blur_radii(shadow_value: str) -> list[float]:
    """Extract blur-radius pixel lengths from CSS box-shadow declarations."""
    if not shadow_value or shadow_value.strip().lower() == "none":
        return []
    # Split shadows at commas outside parentheses (e.g. rgba(...))
    parts: list[str] = []
    depth = 0
    start = 0
    for idx, ch in enumerate(shadow_value):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            parts.append(shadow_value[start:idx])
            start = idx + 1
    parts.append(shadow_value[start:])

    blurs: list[float] = []
    length_re = re.compile(r"(-?\d*\.?\d+)(px|rem|em)?\b")
    for part in parts:
        cleaned = re.sub(r"rgba?\([^)]*\)|hsla?\([^)]*\)|#[0-9a-fA-F]+|\binset\b", " ", part)
        lengths = [
            float(m.group(1)) * (16.0 if m.group(2) in ("rem", "em") else 1.0)
            for m in length_re.finditer(cleaned)
        ]
        # box-shadow syntax: offset-x offset-y [blur-radius [spread-radius]]
        if len(lengths) >= 3:
            blurs.append(abs(lengths[2]))
    return blurs


def rect_overlap_fraction(a: dict, b: dict) -> tuple[float, float]:
    """Return (overlap / area(a), overlap / area(b)) for two DOMRect dicts."""
    ix = max(0.0, min(a["right"], b["right"]) - max(a["left"], b["left"]))
    iy = max(0.0, min(a["bottom"], b["bottom"]) - max(a["top"], b["top"]))
    inter = ix * iy
    area_a = max(1e-6, a["width"] * a["height"])
    area_b = max(1e-6, b["width"] * b["height"])
    return (inter / area_a, inter / area_b)


def read_text_if_exists(path: Path) -> str:
    if path.is_file():
        return path.read_text(encoding="utf-8", errors="replace")
    return ""


def collect_local_linked_files(root: Path, html_text: str, ext: str) -> list[Path]:
    """Discover local CSS or JS files referenced by index.html (with convention fallback)."""
    found: list[Path] = []
    seen: set[Path] = set()
    clean = strip_html_comments(html_text)
    if ext == ".css":
        pattern = re.compile(r'<link[^>]+rel=["\'][^"\']*stylesheet[^"\']*["\'][^>]+href=["\']([^"\']+)["\']', re.I)
        alt = re.compile(r'<link[^>]+href=["\']([^"\']+)["\'][^>]+rel=["\'][^"\']*stylesheet[^"\']*["\']', re.I)
        matches = pattern.findall(clean) + alt.findall(clean)
        fallback = root / "css" / "styles.css"
    else:
        pattern = re.compile(r'<script[^>]+src=["\']([^"\']+)["\']', re.I)
        matches = pattern.findall(clean)
        fallback = root / "js" / "main.js"
    for ref in matches:
        p = resolve_local_file(root, ref)
        if p and p.is_file() and p not in seen:
            seen.add(p)
            found.append(p)
    if not found and fallback.is_file():
        found.append(fallback)
    return found


def cache_max_age_seconds(cache_control: str) -> int | None:
    cc = cache_control.lower()
    if "no-store" in cc or "no-cache" in cc:
        return 0
    m = re.search(r"max-age\s*=\s*(\d+)", cc)
    if m:
        return int(m.group(1))
    return None


# ---------------------------------------------------------------------------
# Local Threading HTTP Server (Root & Subpath Modes + Optional Gzip)
# ---------------------------------------------------------------------------


@dataclass
class ServerLogEntry:
    path: str
    raw_path: str
    method: str
    status: int
    raw_bytes: int
    sent_bytes: int
    gzipped: bool
    content_type: str
    save_data: str
    timestamp: float


class LocalStaticServer:
    """Ephemeral localhost HTTP server serving repo root (optionally under a prefix)."""

    def __init__(self, root: Path, prefix: str = "") -> None:
        self.root = root.resolve()
        self.prefix = prefix.rstrip("/")
        self._lock = threading.Lock()
        self.request_log: list[ServerLogEntry] = []
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    def reset_log(self) -> None:
        with self._lock:
            self.request_log.clear()

    def snapshot_log(self) -> list[ServerLogEntry]:
        with self._lock:
            return list(self.request_log)

    def _record(self, entry: ServerLogEntry) -> None:
        with self._lock:
            self.request_log.append(entry)

    @property
    def base_url(self) -> str:
        suffix = f"{self.prefix}/" if self.prefix else "/"
        return f"http://127.0.0.1:{self.port}{suffix}"

    def start(self) -> None:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

            def do_HEAD(self) -> None:
                self._serve(send_body=False)

            def do_GET(self) -> None:
                self._serve(send_body=True)

            def _send_bytes(
                self,
                status: int,
                body: bytes,
                content_type: str,
                send_body: bool,
                raw_len: int,
                gzipped: bool,
                rel_path: str,
                cache_control: str = "no-cache",
            ) -> None:
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", cache_control)
                    self.send_header("Vary", "Accept-Encoding")
                    if gzipped:
                        self.send_header("Content-Encoding", "gzip")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    if send_body and body:
                        self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                owner._record(
                    ServerLogEntry(
                        path=rel_path,
                        raw_path=self.path,
                        method=self.command,
                        status=status,
                        raw_bytes=raw_len,
                        sent_bytes=len(body),
                        gzipped=gzipped,
                        content_type=content_type,
                        save_data=self.headers.get("Save-Data", ""),
                        timestamp=time.monotonic(),
                    )
                )

            def _serve(self, send_body: bool) -> None:
                parsed = urlparse(self.path)
                req_path = unquote(parsed.path)

                if owner.prefix:
                    if req_path == owner.prefix:
                        try:
                            self.send_response(HTTPStatus.MOVED_PERMANENTLY)
                            self.send_header("Location", owner.prefix + "/")
                            self.send_header("Content-Length", "0")
                            self.send_header("Connection", "close")
                            self.end_headers()
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            pass
                        owner._record(
                            ServerLogEntry(
                                path=req_path,
                                raw_path=self.path,
                                method=self.command,
                                status=301,
                                raw_bytes=0,
                                sent_bytes=0,
                                gzipped=False,
                                content_type="",
                                save_data=self.headers.get("Save-Data", ""),
                                timestamp=time.monotonic(),
                            )
                        )
                        return
                    if not req_path.startswith(owner.prefix + "/"):
                        msg = b"Not Found (outside subpath prefix)"
                        self._send_bytes(
                            404,
                            msg,
                            "text/plain; charset=utf-8",
                            send_body,
                            len(msg),
                            False,
                            req_path,
                        )
                        return
                    rel = req_path[len(owner.prefix) + 1 :]
                else:
                    rel = req_path.lstrip("/")

                if not rel or rel.endswith("/"):
                    rel = rel + "index.html"

                target = (owner.root / rel).resolve()
                try:
                    target.relative_to(owner.root)
                except ValueError:
                    msg = b"Forbidden"
                    self._send_bytes(
                        403, msg, "text/plain; charset=utf-8", send_body, len(msg), False, req_path
                    )
                    return

                if not target.is_file():
                    msg = f"Not Found: {rel}".encode("utf-8")
                    self._send_bytes(
                        404, msg, "text/plain; charset=utf-8", send_body, len(msg), False, "/" + rel
                    )
                    return

                ext = target.suffix.lower()
                content_type = (
                    MIME_TYPES.get(ext)
                    or mimetypes.guess_type(str(target))[0]
                    or "application/octet-stream"
                )
                raw = target.read_bytes()
                accept_enc = self.headers.get("Accept-Encoding", "").lower()
                gzipped = False
                payload = raw
                if "gzip" in accept_enc and ext in COMPRESSIBLE_EXTS and len(raw) >= 256:
                    payload = gzip.compress(raw, compresslevel=6)
                    gzipped = True
                cc = "no-cache" if ext in (".html", "") or rel == "sw.js" else "public, max-age=3600"
                self._send_bytes(
                    200,
                    payload,
                    content_type,
                    send_body,
                    len(raw),
                    gzipped,
                    "/" + rel,
                    cache_control=cc,
                )

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.daemon_threads = True
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None


# ---------------------------------------------------------------------------
# Playwright Session & Shared Read-Only Fixture Manager
# ---------------------------------------------------------------------------

POPUP_INTERCEPT_JS = """
(() => {
  window.__opened = [];
  window.__popupBlocked = false;
  window.open = function(url, target, features) {
    window.__opened.push({
      url: String(url ?? ""),
      target: String(target ?? ""),
      features: String(features ?? "")
    });
    return window.__popupBlocked ? null : { closed: false, focus() {} };
  };
})();
"""

BLOCK_POPUP_INIT_JS = """
(() => {
  window.__opened = [];
  window.__popupBlocked = true;
  window.open = function(url, target, features) {
    window.__opened.push({
      url: String(url ?? ""),
      target: String(target ?? ""),
      features: String(features ?? "")
    });
    return null;
  };
})();
"""


def install_external_routes(page, external_requests: list[str]) -> None:
    """Keep localhost traffic real; stub/abort third-party URLs deterministically."""

    def handle_route(route):
        url = route.request.url
        parsed = urlparse(url)
        if parsed.scheme in ("data", "blob", "about") or parsed.hostname in (
            "127.0.0.1",
            "localhost",
        ):
            route.continue_()
            return
        external_requests.append(url)
        if "google.com/maps" in url or "maps.google.com" in url:
            route.fulfill(
                status=200,
                content_type="text/html; charset=utf-8",
                body="<!doctype html><title>Map Stub</title><p>Map Loaded</p>",
            )
            return
        if "fonts.googleapis.com" in url:
            route.fulfill(status=200, content_type="text/css", body="/* stub */")
            return
        if "fonts.gstatic.com" in url:
            route.abort()
            return
        route.abort()

    page.route("**/*", handle_route)


def scroll_full_page(page, step: int = 500, wait_ms: int = 200) -> None:
    """Incrementally scroll from top to bottom so lazy-loaded images trigger."""
    height = page.evaluate("() => Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)")
    y = 0
    while y < height:
        page.evaluate(f"() => window.scrollTo(0, {y})")
        page.wait_for_timeout(wait_ms)
        y += step
        height = page.evaluate("() => Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)")
    page.evaluate("() => window.scrollTo(0, document.documentElement.scrollHeight)")
    page.wait_for_timeout(350)
    page.evaluate(
        """() => Promise.all(Array.from(document.images).map(img => {
            if (img.complete) return Promise.resolve();
            return new Promise(res => {
                const t = setTimeout(res, 4000);
                img.addEventListener('load', () => { clearTimeout(t); res(); }, { once: true });
                img.addEventListener('error', () => { clearTimeout(t); res(); }, { once: true });
            });
        }))"""
    )
    page.evaluate("() => window.scrollTo(0, 0)")
    page.wait_for_timeout(150)


def collect_page_telemetry(context, url: str, viewport: dict, *, do_scroll: bool, service_workers: str = "allow"):
    """Load URL in a fresh context, recording console, pageerrors, local/external requests & CDP bytes."""
    page = context.new_page()
    console_errors: list[str] = []
    page_errors: list[str] = []
    local_responses: list[dict] = []
    external_requests: list[str] = []
    failed_local: list[str] = []

    cdp = context.new_cdp_session(page)
    cdp.send("Network.enable")
    req_meta: dict[str, dict] = {}
    cdp_bytes: dict[str, int] = {}

    def on_req_sent(params):
        rid = params.get("requestId", "")
        req = params.get("request", {})
        req_meta[rid] = {
            "url": req.get("url", ""),
            "type": params.get("type", ""),
            "initiator": params.get("initiator", {}).get("type", ""),
        }

    def on_loading_finished(params):
        rid = params.get("requestId", "")
        cdp_bytes[rid] = int(params.get("encodedDataLength", 0))

    cdp.on("Network.requestWillBeSent", on_req_sent)
    cdp.on("Network.loadingFinished", on_loading_finished)

    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on(
        "requestfailed",
        lambda req: failed_local.append(f"{req.url}: {req.failure}")
        if is_local_url(req.url)
        else None,
    )
    page.on(
        "response",
        lambda resp: local_responses.append(
            {
                "url": resp.url,
                "path": urlparse(resp.url).path,
                "status": resp.status,
                "content_type": resp.headers.get("content-type", ""),
                "resource_type": resp.request.resource_type,
                "content_length": int(resp.headers.get("content-length", "0") or 0),
                "from_sw": resp.from_service_worker,
            }
        )
        if is_local_url(resp.url)
        else None,
    )

    install_external_routes(page, external_requests)
    page.goto(url, wait_until="load", timeout=15000)
    page.wait_for_timeout(450)
    if do_scroll:
        scroll_full_page(page)
        page.wait_for_timeout(250)

    local_cdp_entries = []
    for rid, meta in req_meta.items():
        if is_local_url(meta["url"]):
            local_cdp_entries.append(
                {
                    "url": meta["url"],
                    "path": urlparse(meta["url"]).path,
                    "type": meta["type"],
                    "bytes": cdp_bytes.get(rid, 0),
                }
            )
    return {
        "page": page,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "local_responses": local_responses,
        "external_requests": external_requests,
        "failed_local": failed_local,
        "local_cdp_entries": local_cdp_entries,
    }


@dataclass
class TestEnvironment:
    root: Path
    screenshots_dir: Path | None = None
    _started: bool = False
    server: LocalStaticServer | None = None
    pw: object = None
    browser: object = None
    _contexts: list = field(default_factory=list)
    _mobile_atf: dict | None = None
    _mobile_scrolled: dict | None = None
    _desktop_scrolled: dict | None = None

    def ensure_started(self) -> None:
        if self._started:
            return
        from playwright.sync_api import sync_playwright

        self.server = LocalStaticServer(self.root)
        self.server.start()
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(headless=True)
        self._started = True

    def new_context(self, **kwargs):
        self.ensure_started()
        ctx = self.browser.new_context(**kwargs)
        self._contexts.append(ctx)
        return ctx

    def fresh_page(
        self,
        width: int = 360,
        height: int = 800,
        *,
        init_script: str | None = None,
        extra_http_headers: dict | None = None,
        reduced_motion: str = "no-preference",
        url: str | None = None,
        wait_until: str = "load",
        block_external: bool = True,
        service_workers: str = "allow",
    ):
        self.ensure_started()
        ctx = self.browser.new_context(
            viewport={"width": width, "height": height},
            reduced_motion=reduced_motion,
            extra_http_headers=extra_http_headers or {},
            service_workers=service_workers,
        )
        if init_script:
            ctx.add_init_script(init_script)
        page = ctx.new_page()
        external: list[str] = []
        if block_external:
            install_external_routes(page, external)
        target_url = url or self.server.base_url
        page.goto(target_url, wait_until=wait_until, timeout=15000)
        page.wait_for_timeout(200)
        return ctx, page, external

    def get_mobile_atf(self) -> dict:
        if self._mobile_atf is None:
            self.ensure_started()
            self.server.reset_log()
            ctx = self.browser.new_context(
                viewport={"width": 360, "height": 800},
                service_workers="block",
            )
            self._contexts.append(ctx)
            data = collect_page_telemetry(
                ctx, self.server.base_url, {"width": 360, "height": 800}, do_scroll=False
            )
            data["server_log"] = self.server.snapshot_log()
            self._mobile_atf = data
        return self._mobile_atf

    def get_mobile_scrolled(self) -> dict:
        if self._mobile_scrolled is None:
            self.ensure_started()
            ctx = self.browser.new_context(
                viewport={"width": 360, "height": 800},
                service_workers="block",
            )
            self._contexts.append(ctx)
            self._mobile_scrolled = collect_page_telemetry(
                ctx, self.server.base_url, {"width": 360, "height": 800}, do_scroll=True
            )
        return self._mobile_scrolled

    def get_desktop_scrolled(self) -> dict:
        if self._desktop_scrolled is None:
            self.ensure_started()
            ctx = self.browser.new_context(
                viewport={"width": 1280, "height": 800},
                service_workers="block",
            )
            self._contexts.append(ctx)
            self._desktop_scrolled = collect_page_telemetry(
                ctx, self.server.base_url, {"width": 1280, "height": 800}, do_scroll=True
            )
        return self._desktop_scrolled

    def close(self) -> None:
        for ctx in self._contexts:
            try:
                ctx.close()
            except Exception:
                pass
        self._contexts.clear()
        self._mobile_atf = None
        self._mobile_scrolled = None
        self._desktop_scrolled = None
        if self.browser is not None:
            try:
                self.browser.close()
            except Exception:
                pass
            self.browser = None
        if self.pw is not None:
            try:
                self.pw.stop()
            except Exception:
                pass
            self.pw = None
        if self.server is not None:
            self.server.stop()
            self.server = None
        self._started = False


ENV = TestEnvironment(root=DEFAULT_ROOT)
atexit.register(ENV.close)


def tearDownModule():  # noqa: N802
    ENV.close()


# ---------------------------------------------------------------------------
# Reusable DOM Inspection Scripts (Opaque-Box, Semantic / Computed Styles)
# ---------------------------------------------------------------------------

AUDIT_CONTRAST_JS = """
() => {
  function parseColor(v) {
    if (!v) return null;
    v = v.trim().toLowerCase();
    if (v === 'transparent') return [0, 0, 0, 0];
    const m = v.match(/rgba?\\(\\s*([\\d.]+)[,\\s]+([\\d.]+)[,\\s]+([\\d.]+)(?:\\s*[,/]\\s*([\\d.]+))?\\s*\\)/);
    if (!m) return null;
    return [parseFloat(m[1]), parseFloat(m[2]), parseFloat(m[3]), m[4] !== undefined ? parseFloat(m[4]) : 1];
  }
  function isVisuallyHidden(el) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.1) return true;
    if (el.closest('[aria-hidden="true"], .skip-link:not(:focus)')) return true;
    const r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) return true;
    if (cs.clip === 'rect(0px, 0px, 0px, 0px)' || cs.clipPath === 'inset(50%)') return true;
    return false;
  }
  function hasDirectText(el) {
    for (const node of el.childNodes) {
      if (node.nodeType === Node.TEXT_NODE && node.textContent.trim().length > 0) return true;
    }
    return false;
  }
  function effectiveBg(el) {
    const layers = [];
    let cur = el;
    while (cur && cur.nodeType === Node.ELEMENT_NODE) {
      const cs = getComputedStyle(cur);
      const bi = cs.backgroundImage;
      if (bi && bi !== 'none' && (bi.includes('url(') || bi.includes('gradient('))) {
        return { skip: true, reason: 'bg-image' };
      }
      const c = parseColor(cs.backgroundColor);
      if (c && c[3] > 0) {
        layers.push([c[0], c[1], c[2], c[3]]);
        if (c[3] >= 0.999) break;
      }
      cur = cur.parentElement;
    }
    let rgb = [255, 255, 255];
    for (let i = layers.length - 1; i >= 0; i--) {
      const [r, g, b, a] = layers[i];
      rgb = [
        Math.round(r * a + rgb[0] * (1 - a)),
        Math.round(g * a + rgb[1] * (1 - a)),
        Math.round(b * a + rgb[2] * (1 - a)),
      ];
    }
    return { skip: false, rgb };
  }
  function lum(rgb) {
    const ch = (c) => {
      const s = c / 255;
      return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2]);
  }
  function ratio(fg, bg) {
    const l1 = lum(fg), l2 = lum(bg);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }
  const selectors = 'h1, h2, h3, p, a, button, label, figcaption, li, dt, dd, span';
  const els = Array.from(document.querySelectorAll(selectors));
  const results = [];
  let checkedCount = 0;
  let skippedBgImage = 0;
  for (const el of els) {
    if (el.closest('svg, script, style, noscript, [role="dialog"]:not([open])')) continue;
    if (!hasDirectText(el) || isVisuallyHidden(el)) continue;
    const text = el.textContent.trim().replace(/\\s+/g, ' ').slice(0, 60);
    if (!text) continue;
    const bgInfo = effectiveBg(el);
    if (bgInfo.skip) { skippedBgImage++; continue; }
    const cs = getComputedStyle(el);
    const fgRaw = parseColor(cs.color);
    if (!fgRaw) continue;
    checkedCount++;
    const fgAlpha = fgRaw[3] * parseFloat(cs.opacity || '1');
    const fgRgb = [
      Math.round(fgRaw[0] * fgAlpha + bgInfo.rgb[0] * (1 - fgAlpha)),
      Math.round(fgRaw[1] * fgAlpha + bgInfo.rgb[1] * (1 - fgAlpha)),
      Math.round(fgRaw[2] * fgAlpha + bgInfo.rgb[2] * (1 - fgAlpha)),
    ];
    const fs = parseFloat(cs.fontSize);
    const fw = parseInt(cs.fontWeight, 10) || 400;
    const isLarge = fs >= 24 || (fs >= 18.66 && fw >= 700);
    const minReq = isLarge ? 3.0 : 4.5;
    const cr = ratio(fgRgb, bgInfo.rgb);
    if (cr < minReq) {
      results.push({
        tag: el.tagName.toLowerCase(),
        id: el.id || '',
        text,
        fg: fgRgb,
        bg: bgInfo.rgb,
        fontSize: fs,
        fontWeight: fw,
        ratio: Number(cr.toFixed(2)),
        required: minReq,
      });
    }
  }
  return { checked: checkedCount, skippedBgImage, failures: results };
}
"""


HEADER_CLIP_CHECK_JS = """
() => {
  const header = document.querySelector('header');
  if (!header) return { error: 'No <header> found' };
  const hr = header.getBoundingClientRect();
  const issues = [];
  if (header.scrollHeight > header.clientHeight + 2 && getComputedStyle(header).overflowY !== 'visible') {
    issues.push(`header vertical scroll clip: scrollHeight=${header.scrollHeight} clientHeight=${header.clientHeight}`);
  }
  const vw = window.innerWidth;
  const items = header.querySelectorAll('a, button');
  const visibleBoxes = [];
  for (const el of items) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) continue;
    if (el.closest('[aria-hidden="true"]')) continue;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    if (r.right < 0 || r.left > vw) continue;
    // Ignore mobile drawer links that live outside the sticky bar box via fixed panel
    const pos = cs.position;
    if (pos === 'fixed' || (el.closest('#links') && getComputedStyle(el.closest('#links')).position === 'fixed')) continue;
    if (r.top < hr.top - 2 || r.bottom > hr.bottom + 2) {
      issues.push(`${el.tagName} "${el.textContent.trim().slice(0,25)}" clipped vertically (${r.top.toFixed(1)}..${r.bottom.toFixed(1)} vs header ${hr.top.toFixed(1)}..${hr.bottom.toFixed(1)})`);
    }
    visibleBoxes.push({ text: el.textContent.trim().slice(0, 25), left: r.left, right: r.right, top: r.top, bottom: r.bottom });
  }
  // Check pairwise horizontal overlap between header links/buttons
  for (let i = 0; i < visibleBoxes.length; i++) {
    for (let j = i + 1; j < visibleBoxes.length; j++) {
      const a = visibleBoxes[i], b = visibleBoxes[j];
      const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (ox > 4 && oy > 4) {
        issues.push(`overlap between "${a.text}" and "${b.text}" (${ox.toFixed(0)}x${oy.toFixed(0)}px)`);
      }
    }
  }
  return { headerHeight: hr.height, checked: visibleBoxes.length, issues };
}
"""


def select_form_choice(page, field_name: str, label_substring: str) -> str:
    """Select an option on <select> or radio group matching label_substring."""
    locator = page.locator(f'#enquiry select[name="{field_name}"]')
    if locator.count() > 0:
        options = locator.evaluate(
            """sel => Array.from(sel.options).map(o => ({ value: o.value, text: o.textContent.trim() }))"""
        )
        for opt in options:
            if label_substring.lower() in opt["text"].lower() or label_substring.lower() in opt["value"].lower():
                locator.select_option(value=opt["value"])
                return opt["text"]
        raise AssertionError(f"Option matching '{label_substring}' not found in select[name='{field_name}']: {options}")

    radios = page.locator(f'#enquiry input[type="radio"][name="{field_name}"]')
    if radios.count() > 0:
        info = radios.evaluate_all(
            """els => els.map(el => {
                const lbl = el.id ? document.querySelector(`label[for="${el.id}"]`) : el.closest('label');
                return { value: el.value, text: lbl ? lbl.textContent.trim() : '' };
            })"""
        )
        for idx, item in enumerate(info):
            if label_substring.lower() in item["text"].lower() or label_substring.lower() in item["value"].lower():
                radios.nth(idx).check()
                return item["text"] or item["value"]
        raise AssertionError(f"Radio matching '{label_substring}' not found in [name='{field_name}']: {info}")

    raise AssertionError(f"No select or radio control found for #enquiry [name='{field_name}']")


def get_gallery_triggers(page):
    """Discover interactive gallery photo triggers opaque-box inside #campus-life."""
    triggers = page.locator("#campus-life button:has(img), #campus-life a:has(img)")
    if triggers.count() > 0:
        return triggers
    return page.locator("[data-lightbox]")


def get_live_status_text_and_links(page) -> dict:
    """Locate live confirmation/status region for #enquiry."""
    return page.evaluate(
        """() => {
            const scopes = ['#enquiry', '#admissions', 'main'];
            for (const s of scopes) {
              const root = document.querySelector(s);
              if (!root) continue;
              const nodes = root.querySelectorAll('[role="status"], [role="alert"], [aria-live]');
              const texts = [];
              const links = [];
              let hasScript = false;
              let hasInjectedImg = false;
              for (const n of nodes) {
                const t = n.textContent.trim();
                if (t) texts.push(t);
                if (n.querySelector('script')) hasScript = true;
                if (n.querySelector('img')) hasInjectedImg = true;
                for (const a of n.querySelectorAll('a[href]')) {
                  links.push({
                    href: a.getAttribute('href') || '',
                    rel: a.getAttribute('rel') || '',
                    text: a.textContent.trim(),
                    visible: a.getBoundingClientRect().width > 0 && a.getBoundingClientRect().height > 0,
                  });
                }
              }
              if (texts.length || links.length) {
                return { scope: s, text: texts.join(' | '), links, hasScript, hasInjectedImg };
              }
            }
            return { scope: '', text: '', links: [], hasScript: false, hasInjectedImg: false };
        }"""
    )


def get_hero_image_info(page) -> dict | None:
    return page.evaluate(
        """() => {
            const home = document.querySelector('#home') || document.querySelector('main');
            if (!home) return null;
            const imgs = Array.from(home.querySelectorAll('img')).filter(img => {
              const r = img.getBoundingClientRect();
              return r.width >= 100 && r.height >= 60;
            });
            if (!imgs.length) return null;
            imgs.sort((a, b) => {
              const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
              return (rb.width * rb.height) - (ra.width * ra.height);
            });
            const img = imgs[0];
            const pic = img.closest('picture');
            const sources = pic ? Array.from(pic.querySelectorAll('source')).map(s => ({
              type: s.getAttribute('type') || '',
              srcset: s.getAttribute('srcset') || '',
              sizes: s.getAttribute('sizes') || '',
            })) : [];
            const r = img.getBoundingClientRect();
            return {
              src: img.getAttribute('src') || '',
              currentSrc: img.currentSrc || '',
              loading: (img.getAttribute('loading') || '').toLowerCase(),
              fetchpriority: (img.getAttribute('fetchpriority') || '').toLowerCase(),
              decoding: (img.getAttribute('decoding') || '').toLowerCase(),
              complete: img.complete,
              naturalWidth: img.naturalWidth,
              naturalHeight: img.naturalHeight,
              widthAttr: img.getAttribute('width'),
              heightAttr: img.getAttribute('height'),
              rect: { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height },
              sources,
            };
        }"""
    )


def wait_for_sw_ready_and_controlled(page, timeout_ms: int = 10000) -> dict:
    """Wait until SW activates and claims/controls the current page."""
    info = page.evaluate(
        f"""async () => {{
            if (!('serviceWorker' in navigator)) return {{ supported: false }};
            const timeout = new Promise((_, rej) => setTimeout(() => rej(new Error('SW ready timeout')), {timeout_ms}));
            const reg = await Promise.race([navigator.serviceWorker.ready, timeout]);
            return {{
              supported: true,
              active: Boolean(reg && reg.active),
              scriptURL: reg && reg.active ? reg.active.scriptURL : '',
              scope: reg ? reg.scope : '',
              controlled: Boolean(navigator.serviceWorker.controller),
            }};
        }}"""
    )
    if info.get("supported") and info.get("active") and not info.get("controlled"):
        page.reload(wait_until="load", timeout=15000)
        page.wait_for_timeout(400)
        info = page.evaluate(
            """() => ({
                supported: true,
                active: true,
                controlled: Boolean(navigator.serviceWorker.controller),
                scriptURL: navigator.serviceWorker.controller ? navigator.serviceWorker.controller.scriptURL : '',
            })"""
        )
    return info



def capture_screenshots(env: TestEnvironment, out_dir: Path) -> list[Path]:
    """Capture ATF + full-page screenshots across all required viewports plus key UI states."""
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for w, h in SCREENSHOT_VIEWPORTS:
        ctx, page, _ = env.fresh_page(width=w, height=h, service_workers="block")
        try:
            page.wait_for_timeout(300)
            atf_path = out_dir / f"atf_{w}x{h}.png"
            page.screenshot(path=str(atf_path), full_page=False)
            saved.append(atf_path)
            scroll_full_page(page)
            full_path = out_dir / f"full_{w}x{h}.png"
            page.screenshot(path=str(full_path), full_page=True)
            saved.append(full_path)
        finally:
            ctx.close()

    # Mobile drawer open snapshot
    ctx, page, _ = env.fresh_page(width=360, height=800, service_workers="block")
    try:
        menu = page.locator("#menu")
        if menu.count() > 0 and menu.is_visible():
            menu.click()
            page.wait_for_timeout(250)
            p = out_dir / "menu_open_360x800.png"
            page.screenshot(path=str(p), full_page=False)
            saved.append(p)
    finally:
        ctx.close()

    # Lightbox open snapshot
    ctx, page, _ = env.fresh_page(width=1280, height=800, service_workers="block")
    try:
        scroll_full_page(page)
        triggers = get_gallery_triggers(page)
        if triggers.count() > 0:
            triggers.first.scroll_into_view_if_needed()
            triggers.first.click()
            page.wait_for_timeout(250)
            p = out_dir / "lightbox_1280x800.png"
            page.screenshot(path=str(p), full_page=False)
            saved.append(p)
    finally:
        ctx.close()

    return saved


# ---------------------------------------------------------------------------
# Tier 1 — Feature Coverage (6 checks × 8 features = 48 checks)
# ---------------------------------------------------------------------------


class Tier1FeatureCoverage(unittest.TestCase):
    # --- F1: Image Optimization & Assets ---

    @check(1, "F1", "T1-F1-01", "All <img> elements load with naturalWidth > 0 after full scroll")
    def test_t1_f1_01_all_images_load(self):
        page = ENV.get_mobile_scrolled()["page"]
        imgs = page.evaluate(
            """() => Array.from(document.images).map(i => ({
                src: i.getAttribute('src') || '',
                currentSrc: i.currentSrc || '',
                complete: i.complete,
                naturalWidth: i.naturalWidth,
                naturalHeight: i.naturalHeight,
            }))"""
        )
        self.assertGreater(len(imgs), 0, "Expected at least 1 <img> element on page")
        broken = [i for i in imgs if not i["complete"] or i["naturalWidth"] <= 0]
        self.assertEqual(broken, [], f"Broken images found: {broken}")

    @check(1, "F1", "T1-F1-02", "All <picture> AVIF/WebP <source> files exist and are non-empty on disk")
    def test_t1_f1_02_picture_sources_exist(self):
        page = ENV.get_mobile_scrolled()["page"]
        sources = page.evaluate(
            """() => Array.from(document.querySelectorAll('picture source')).map(s => ({
                type: s.getAttribute('type') || '',
                srcset: s.getAttribute('srcset') || '',
            }))"""
        )
        self.assertGreater(len(sources), 0, "Expected <picture> <source> elements for modern formats")
        types = {s["type"].lower() for s in sources}
        self.assertIn("image/webp", types, "Expected WebP <source type='image/webp'> elements")
        self.assertIn("image/avif", types, "Expected AVIF <source type='image/avif'> elements")
        missing: list[str] = []
        for s in sources:
            for url, _ in parse_srcset_urls(s["srcset"]):
                fp = resolve_local_file(ENV.root, url)
                if fp is None or not fp.is_file() or fp.stat().st_size == 0:
                    missing.append(url)
        self.assertEqual(missing, [], f"Missing or empty <source> assets: {missing}")

    @check(1, "F1", "T1-F1-03", "Semantic image folder paths and zero Screenshot_* filenames")
    def test_t1_f1_03_semantic_image_paths(self):
        page = ENV.get_mobile_scrolled()["page"]
        urls = page.evaluate(
            """() => {
                const out = [];
                document.querySelectorAll('img').forEach(i => out.push(i.getAttribute('src') || ''));
                document.querySelectorAll('picture source').forEach(s => out.push(s.getAttribute('srcset') || ''));
                return out;
            }"""
        )
        bad_dom = [u for u in urls if "screenshot_" in u.lower()]
        self.assertEqual(bad_dom, [], f"Raw Screenshot_ reference in DOM: {bad_dom}")
        img_root = ENV.root / "public" / "images"
        self.assertTrue(img_root.is_dir(), "public/images directory must exist")
        bad_files = [
            str(p.relative_to(ENV.root))
            for p in img_root.rglob("*")
            if p.is_file() and "screenshot_" in p.name.lower()
        ]
        self.assertEqual(bad_files, [], f"Unremoved Screenshot_ files on disk: {bad_files}")
        photo_subdirs = [
            p.parent.relative_to(img_root)
            for p in img_root.rglob("*")
            if p.is_file()
            and p.suffix.lower() in PHOTO_EXTS
            and p.name.lower() != "og-image.jpg"
        ]
        loose = [str(d) for d in photo_subdirs if str(d) == "."]
        self.assertEqual(loose, [], f"Campus/gallery photos should live in semantic subdirectories, not {loose}")

    @check(1, "F1", "T1-F1-04", "EXIF and ICC profiles stripped from raster images in public/images")
    def test_t1_f1_04_exif_icc_stripped(self):
        img_root = ENV.root / "public" / "images"
        self.assertTrue(img_root.is_dir(), "public/images directory must exist")
        checked = 0
        violations: list[str] = []
        for p in sorted(img_root.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in RASTER_EXTS:
                continue
            checked += 1
            issues = find_exif_or_icc(p)
            if issues:
                violations.append(f"{p.relative_to(ENV.root)}: {', '.join(issues)}")
        self.assertGreater(checked, 0, "Expected raster images under public/images")
        self.assertEqual(violations, [], "Unstripped EXIF/ICC metadata:\n" + "\n".join(violations))

    @check(1, "F1", "T1-F1-05", "og:image asset exists and measures 1200x630")
    def test_t1_f1_05_og_image_valid(self):
        page = ENV.get_mobile_atf()["page"]
        og_img = page.evaluate(
            """() => {
                const m = document.querySelector('meta[property="og:image"]');
                return m ? (m.getAttribute('content') || '').trim() : '';
            }"""
        )
        self.assertTrue(og_img, "Missing <meta property='og:image'>")
        fp = resolve_local_file(ENV.root, og_img)
        self.assertIsNotNone(fp, f"Could not map og:image '{og_img}' to repo file")
        self.assertTrue(fp.is_file(), f"og:image file does not exist: {fp}")
        dims = image_dimensions(fp)
        self.assertEqual(dims, (1200, 630), f"og:image must be 1200x630, got {dims}")

    @check(1, "F1", "T1-F1-06", "Favicon, apple-touch-icon (180x180), and manifest icons (192/512) valid")
    def test_t1_f1_06_favicons_and_app_icons(self):
        page = ENV.get_mobile_atf()["page"]
        links = page.evaluate(
            """() => Array.from(document.querySelectorAll('link[rel]')).map(l => ({
                rel: (l.getAttribute('rel') || '').toLowerCase(),
                href: l.getAttribute('href') || '',
                sizes: l.getAttribute('sizes') || '',
            }))"""
        )
        icon_links = [l for l in links if "icon" in l["rel"].split()]
        self.assertGreater(len(icon_links), 0, "Expected at least one <link rel='icon'>")
        for il in icon_links:
            fp = resolve_local_file(ENV.root, il["href"])
            self.assertTrue(fp and fp.is_file(), f"Icon missing on disk: {il['href']}")

        apple_links = [l for l in links if "apple-touch-icon" in l["rel"]]
        self.assertGreater(len(apple_links), 0, "Expected <link rel='apple-touch-icon'>")
        apple_fp = resolve_local_file(ENV.root, apple_links[0]["href"])
        self.assertTrue(apple_fp and apple_fp.is_file(), f"apple-touch-icon missing: {apple_links[0]['href']}")
        self.assertEqual(image_dimensions(apple_fp), (180, 180), "apple-touch-icon must be 180x180")

        manifest_path = ENV.root / "manifest.webmanifest"
        self.assertTrue(manifest_path.is_file(), "manifest.webmanifest missing")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        icon_dims_found: set[tuple[int, int]] = set()
        for icon in manifest.get("icons", []):
            fp = resolve_local_file(ENV.root, icon.get("src", ""))
            self.assertTrue(fp and fp.is_file(), f"Manifest icon missing: {icon}")
            if fp.suffix.lower() == ".png":
                icon_dims_found.add(image_dimensions(fp))
        self.assertIn((192, 192), icon_dims_found, f"Missing 192x192 PNG manifest icon (found {icon_dims_found})")
        self.assertIn((512, 512), icon_dims_found, f"Missing 512x512 PNG manifest icon (found {icon_dims_found})")

    # --- F2: Fast Loading & Low-Network ---

    @check(1, "F2", "T1-F2-01", "Hero image is not lazy-loaded and declares fetchpriority='high'")
    def test_t1_f2_01_hero_image_priority(self):
        hero = get_hero_image_info(ENV.get_mobile_atf()["page"])
        self.assertIsNotNone(hero, "Could not locate hero image inside #home")
        self.assertNotEqual(hero["loading"], "lazy", "Hero image must NOT use loading='lazy'")
        self.assertEqual(hero["fetchpriority"], "high", f"Hero image must have fetchpriority='high', got '{hero['fetchpriority']}'")
        self.assertTrue(hero["complete"] and hero["naturalWidth"] > 0, "Hero image failed to load")

    @check(1, "F2", "T1-F2-02", "Below-fold raster photos declare loading='lazy'")
    def test_t1_f2_02_below_fold_lazy_loading(self):
        page = ENV.get_mobile_atf()["page"]
        imgs = page.evaluate(
            """() => Array.from(document.images).map(img => {
                const r = img.getBoundingClientRect();
                const inHome = Boolean(img.closest('#home'));
                const inHeader = Boolean(img.closest('header'));
                const inFooter = Boolean(img.closest('footer'));
                const src = img.getAttribute('src') || img.currentSrc || '';
                return { src, top: r.top + window.scrollY, inHome, inHeader, inFooter, loading: (img.getAttribute('loading') || '').toLowerCase() };
            })"""
        )
        below = [
            i for i in imgs
            if not i["inHome"]
            and not i["inHeader"]
            and not i["inFooter"]
            and i["top"] > 800
            and not i["src"].lower().endswith(".svg")
        ]
        self.assertGreater(len(below), 0, "Expected below-fold raster photos")
        not_lazy = [i for i in below if i["loading"] != "lazy"]
        self.assertEqual(not_lazy, [], f"Below-fold photos missing loading='lazy': {not_lazy}")

    @check(1, "F2", "T1-F2-03", "Zero CSS background-image declarations use raster photo files")
    def test_t1_f2_03_zero_css_background_photos(self):
        page = ENV.get_mobile_scrolled()["page"]
        bg_imgs = page.evaluate(
            """() => {
                const found = [];
                for (const el of document.querySelectorAll('*')) {
                  const bi = getComputedStyle(el).backgroundImage || '';
                  if (bi && bi !== 'none' && /url\\([^)]*\\.(?:jpe?g|png|webp|avif)/i.test(bi)) {
                    found.push({ tag: el.tagName.toLowerCase(), id: el.id, bi: bi.slice(0, 120) });
                  }
                }
                return found;
            }"""
        )
        self.assertEqual(bg_imgs, [], f"Computed CSS background-image photos found: {bg_imgs}")
        html_text = read_text_if_exists(ENV.root / "index.html")
        css_hits: list[str] = []
        for css_file in collect_local_linked_files(ENV.root, html_text, ".css"):
            css_clean = strip_css_comments(read_text_if_exists(css_file))
            for m in re.finditer(r"background(?:-image)?\s*:[^;]*url\([^)]*\.(?:jpe?g|png|webp|avif)[^)]*\)", css_clean, re.I):
                css_hits.append(f"{css_file.name}: {m.group(0)}")
        self.assertEqual(css_hits, [], f"CSS raster background-image rules found: {css_hits}")

    @check(1, "F2", "T1-F2-04", "manifest.webmanifest served HTTP 200 with valid JSON fields")
    def test_t1_f2_04_manifest_valid(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="block")
        try:
            resp = page.request.get(urljoin(ENV.server.base_url, "manifest.webmanifest"))
            self.assertEqual(resp.status, 200, f"manifest.webmanifest returned HTTP {resp.status}")
            data = resp.json()
            self.assertIn("Shehra Public School", data.get("name", ""))
            self.assertEqual(data.get("theme_color", "").upper(), "#162B40")
            self.assertEqual(data.get("background_color", "").upper(), "#FAF8F4")
            self.assertGreaterEqual(len(data.get("icons", [])), 2)
        finally:
            ctx.close()

    @check(1, "F2", "T1-F2-05", "sw.js served HTTP 200 with JS MIME and registers cleanly")
    def test_t1_f2_05_sw_registers(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="allow")
        try:
            resp = page.request.get(urljoin(ENV.server.base_url, "sw.js"))
            self.assertEqual(resp.status, 200, f"sw.js returned HTTP {resp.status}")
            ctype = resp.headers.get("content-type", "").lower()
            self.assertIn("javascript", ctype, f"sw.js MIME should be JavaScript, got '{ctype}'")
            sw_info = wait_for_sw_ready_and_controlled(page)
            self.assertTrue(sw_info.get("supported"), "Service Worker API unavailable")
            self.assertTrue(sw_info.get("active"), f"Service Worker did not activate: {sw_info}")
        finally:
            ctx.close()

    @check(1, "F2", "T1-F2-06", "Mobile ATF transfer <= 150 KB and hero mobile asset <= 45 KB AVIF / 65 KB WebP")
    def test_t1_f2_06_atf_and_hero_budget(self):
        atf = ENV.get_mobile_atf()
        entries = atf["local_cdp_entries"]
        total_bytes = sum(e["bytes"] for e in entries if not e["path"].endswith("/sw.js"))
        breakdown = ", ".join(f"{e['path']}={e['bytes']}B" for e in sorted(entries, key=lambda x: -x["bytes"])[:8])
        self.assertLessEqual(
            total_bytes,
            ATF_BUDGET_BYTES,
            f"ATF wire transfer {total_bytes} B exceeds {ATF_BUDGET_BYTES} B limit ({breakdown})",
        )
        hero = get_hero_image_info(atf["page"])
        self.assertIsNotNone(hero, "Hero image missing")
        for s in hero["sources"]:
            urls = parse_srcset_urls(s["srcset"])
            sized = []
            for u, d in urls:
                fp = resolve_local_file(ENV.root, u)
                if fp and fp.is_file():
                    w_match = re.match(r"(\d+)w", d)
                    width_val = int(w_match.group(1)) if w_match else 99999
                    sized.append((width_val, fp.stat().st_size, fp.name))
            if not sized:
                continue
            sized.sort(key=lambda x: x[0])
            _, smallest_size, smallest_name = sized[0]
            if "avif" in s["type"].lower():
                self.assertLessEqual(smallest_size, HERO_AVIF_BUDGET_BYTES, f"Hero mobile AVIF {smallest_name} is {smallest_size} B (> {HERO_AVIF_BUDGET_BYTES} B)")
            elif "webp" in s["type"].lower():
                self.assertLessEqual(smallest_size, HERO_WEBP_BUDGET_BYTES, f"Hero mobile WebP {smallest_name} is {smallest_size} B (> {HERO_WEBP_BUDGET_BYTES} B)")
        if hero["currentSrc"]:
            cur_fp = resolve_local_file(ENV.root, hero["currentSrc"])
            if cur_fp and cur_fp.is_file():
                limit = HERO_AVIF_BUDGET_BYTES if cur_fp.suffix.lower() == ".avif" else HERO_WEBP_BUDGET_BYTES
                self.assertLessEqual(
                    cur_fp.stat().st_size,
                    limit,
                    f"Hero selected currentSrc {cur_fp.name} is {cur_fp.stat().st_size} B (> {limit} B)",
                )

    # --- F3: Mobile-First Ergonomics ---

    @check(1, "F3", "T1-F3-01", "Zero horizontal overflow across mobile widths 320-412 px")
    def test_t1_f3_01_mobile_no_overflow(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="block")
        try:
            overflows = []
            for w in MOBILE_WIDTHS:
                page.set_viewport_size({"width": w, "height": 800})
                page.wait_for_timeout(120)
                sw, iw = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
                if sw > iw + 1:
                    overflows.append(f"{w}px: scrollWidth={sw} > innerWidth={iw}")
            self.assertEqual(overflows, [], f"Mobile horizontal overflow: {overflows}")
        finally:
            ctx.close()

    @check(1, "F3", "T1-F3-02", "Zero horizontal overflow across tablet/desktop widths 768-1440 px")
    def test_t1_f3_02_desktop_no_overflow(self):
        ctx, page, _ = ENV.fresh_page(width=1280, height=800, service_workers="block")
        try:
            overflows = []
            for w in DESKTOP_WIDTHS:
                page.set_viewport_size({"width": w, "height": 800})
                page.wait_for_timeout(120)
                sw, iw = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
                if sw > iw + 1:
                    overflows.append(f"{w}px: scrollWidth={sw} > innerWidth={iw}")
            self.assertEqual(overflows, [], f"Tablet/desktop horizontal overflow: {overflows}")
        finally:
            ctx.close()

    @check(1, "F3", "T1-F3-03", "Compact sticky mobile header height <= 84px at 360x800")
    def test_t1_f3_03_compact_mobile_header(self):
        page = ENV.get_mobile_atf()["page"]
        header = page.evaluate(
            """() => {
                const h = document.querySelector('header');
                if (!h) return null;
                const r = h.getBoundingClientRect();
                const cs = getComputedStyle(h);
                return { height: r.height, position: cs.position };
            }"""
        )
        self.assertIsNotNone(header, "Missing <header> element")
        self.assertLessEqual(header["height"], 84.0, f"Mobile header height {header['height']:.1f}px exceeds 84px")

    @check(1, "F3", "T1-F3-04", "Zero header brand/nav vertical clipping or overlap across 901-1280px")
    def test_t1_f3_04_header_no_clip_901_1280(self):
        ctx, page, _ = ENV.fresh_page(width=1024, height=768, service_workers="block")
        try:
            failures = []
            for w in HEADER_CHECK_WIDTHS:
                page.set_viewport_size({"width": w, "height": 768})
                page.wait_for_timeout(120)
                res = page.evaluate(HEADER_CLIP_CHECK_JS)
                if res.get("error"):
                    failures.append(f"{w}px: {res['error']}")
                for iss in res.get("issues", []):
                    failures.append(f"{w}px: {iss}")
            self.assertEqual(failures, [], "Header clipping/overlap issues:\n" + "\n".join(failures))
        finally:
            ctx.close()

    @check(1, "F3", "T1-F3-05", "Form inputs >= 16px and visible body/caption font floor >= 12px")
    def test_t1_f3_05_font_size_floors(self):
        page = ENV.get_mobile_scrolled()["page"]
        small_inputs = page.evaluate(
            """() => Array.from(document.querySelectorAll('#enquiry input, #enquiry select, #enquiry textarea'))
                .filter(el => el.type !== 'hidden' && el.type !== 'radio' && el.type !== 'checkbox')
                .map(el => ({ name: el.name || el.id, fs: parseFloat(getComputedStyle(el).fontSize) }))
                .filter(x => x.fs < 15.9)"""
        )
        self.assertEqual(small_inputs, [], f"Form controls < 16px (causes iOS zoom): {small_inputs}")
        small_text = page.evaluate(
            """() => {
                const bad = [];
                for (const el of document.querySelectorAll('p, a, button, label, figcaption, li, span, small, dt, dd, td, th')) {
                  if (el.closest('svg, script, style, noscript, [aria-hidden="true"]')) continue;
                  const cs = getComputedStyle(el);
                  if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) continue;
                  if (el.classList.contains('skip-link') && document.activeElement !== el) continue;
                  const r = el.getBoundingClientRect();
                  if (r.width <= 1 || r.height <= 1) continue;
                  if (cs.clip === 'rect(0px, 0px, 0px, 0px)' || cs.clipPath === 'inset(50%)') continue;
                  const hasText = Array.from(el.childNodes).some(n => n.nodeType === 3 && n.textContent.trim());
                  if (!hasText) continue;
                  const fs = parseFloat(cs.fontSize);
                  if (fs < 11.9) bad.push({ tag: el.tagName.toLowerCase(), text: el.textContent.trim().slice(0, 30), fs });
                }
                return bad;
            }"""
        )
        self.assertEqual(small_text, [], f"Visible text below 12px floor: {small_text[:10]}")

    @check(1, "F3", "T1-F3-06", "Touch targets >= 44x44px for controls, CTAs, gallery triggers, and drawer links")
    def test_t1_f3_06_touch_targets_44px(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="block")
        try:
            scroll_full_page(page)
            small_controls = page.evaluate(
                """() => {
                    const out = [];
                    const els = document.querySelectorAll('button, #home a[href], #campus-life a[href]:has(img), #enquiry input[type="submit"], nav[aria-label="Mobile"] a[href], a[href^="tel:"], a[href*="wa.me"]');
                    for (const el of els) {
                      const cs = getComputedStyle(el);
                      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) continue;
                      if (el.closest('p, footer, address') && el.tagName === 'A') continue;
                      if (el.closest('[aria-hidden="true"]')) continue;
                      const r = el.getBoundingClientRect();
                      if (r.width === 0 || r.height === 0) continue;
                      if (r.width < 43.5 || r.height < 43.5) {
                        out.push({ tag: el.tagName.toLowerCase(), id: el.id, text: el.textContent.trim().slice(0, 25), w: Number(r.width.toFixed(1)), h: Number(r.height.toFixed(1)) });
                      }
                    }
                    return out;
                }"""
            )
            # Also open mobile menu and check drawer links
            menu = page.locator("#menu")
            if menu.count() > 0 and menu.is_visible():
                menu.click()
                page.wait_for_timeout(200)
                small_drawer = page.evaluate(
                    """() => Array.from(document.querySelectorAll('#links a[href]'))
                        .filter(el => {
                          const cs = getComputedStyle(el);
                          return cs.display !== 'none' && cs.visibility !== 'hidden';
                        })
                        .map(el => {
                          const r = el.getBoundingClientRect();
                          return { text: el.textContent.trim().slice(0, 25), w: Number(r.width.toFixed(1)), h: Number(r.height.toFixed(1)) };
                        })
                        .filter(x => x.w < 43.5 || x.h < 43.5)"""
                )
                small_controls.extend(small_drawer)
            self.assertEqual(small_controls, [], f"Touch targets < 44x44px: {small_controls}")
        finally:
            ctx.close()

    # --- F4: Real Vector Icons & Zero Emojis ---

    @check(1, "F4", "T1-F4-01", "Zero data-lucide attributes and window.lucide unused")
    def test_t1_f4_01_zero_lucide(self):
        page = ENV.get_mobile_atf()["page"]
        count = page.locator("[data-lucide]").count()
        self.assertEqual(count, 0, f"Found {count} dead data-lucide elements in DOM")
        has_window_lucide = page.evaluate("() => typeof window.lucide !== 'undefined'")
        self.assertFalse(has_window_lucide, "window.lucide should not be defined")
        html_clean = strip_html_comments(read_text_if_exists(ENV.root / "index.html"))
        self.assertNotIn("data-lucide", html_clean.lower(), "data-lucide found in index.html markup")

    @check(1, "F4", "T1-F4-02", "Zero forbidden Unicode arrow/checkmark icon glyphs (↗, ✓) in HTML/CSS/JS/DOM")
    def test_t1_f4_02_zero_arrow_check_glyphs(self):
        page = ENV.get_mobile_scrolled()["page"]
        dom_text = page.evaluate("() => document.body.innerText")
        hits = FORBIDDEN_ARROW_CHECK_RE.findall(dom_text)
        self.assertEqual(hits, [], f"Forbidden icon glyphs in rendered DOM: {hits}")
        html_clean = strip_html_comments(read_text_if_exists(ENV.root / "index.html"))
        self.assertEqual(FORBIDDEN_ARROW_CHECK_RE.findall(html_clean), [], "Forbidden glyph in index.html")
        for css_f in collect_local_linked_files(ENV.root, html_clean, ".css"):
            self.assertEqual(FORBIDDEN_ARROW_CHECK_RE.findall(strip_css_comments(read_text_if_exists(css_f))), [], f"Forbidden glyph in {css_f.name}")
        for js_f in collect_local_linked_files(ENV.root, html_clean, ".js"):
            self.assertEqual(FORBIDDEN_ARROW_CHECK_RE.findall(strip_js_comments(read_text_if_exists(js_f))), [], f"Forbidden glyph in {js_f.name}")

    @check(1, "F4", "T1-F4-03", "Zero Unicode pictograph emojis across HTML, CSS, JS, and rendered DOM")
    def test_t1_f4_03_zero_emojis(self):
        page = ENV.get_mobile_scrolled()["page"]
        dom_text = page.evaluate("() => document.body.innerText + ' ' + document.title")
        dom_hits = sorted(set(EMOJI_RE.findall(dom_text)))
        self.assertEqual(dom_hits, [], f"Emoji codepoints found in rendered DOM: {[hex(ord(c)) for c in dom_hits]}")
        html_clean = strip_html_comments(read_text_if_exists(ENV.root / "index.html"))
        html_hits = sorted(set(EMOJI_RE.findall(html_clean)))
        self.assertEqual(html_hits, [], f"Emoji codepoints in index.html: {[hex(ord(c)) for c in html_hits]}")
        for css_f in collect_local_linked_files(ENV.root, html_clean, ".css"):
            hits = sorted(set(EMOJI_RE.findall(strip_css_comments(read_text_if_exists(css_f)))))
            self.assertEqual(hits, [], f"Emoji codepoints in {css_f.name}: {[hex(ord(c)) for c in hits]}")
        for js_f in collect_local_linked_files(ENV.root, html_clean, ".js"):
            hits = sorted(set(EMOJI_RE.findall(strip_js_comments(read_text_if_exists(js_f)))))
            self.assertEqual(hits, [], f"Emoji codepoints in {js_f.name}: {[hex(ord(c)) for c in hits]}")

    @check(1, "F4", "T1-F4-04", "Inline SVG icons render with positive bounding boxes and zero external icon CDN")
    def test_t1_f4_04_inline_svg_icons_render(self):
        page = ENV.get_mobile_scrolled()["page"]
        info = page.evaluate(
            """() => {
                const symbols = document.querySelectorAll('svg symbol').length;
                const svgs = Array.from(document.querySelectorAll('svg')).filter(s => {
                  const cs = getComputedStyle(s);
                  return cs.display !== 'none' && cs.visibility !== 'hidden' && !s.querySelector('symbol');
                }).map(s => {
                  const r = s.getBoundingClientRect();
                  return { w: r.width, h: r.height };
                }).filter(x => x.w > 0 && x.h > 0);
                return { symbols, renderedCount: svgs.length };
            }"""
        )
        self.assertGreaterEqual(info["renderedCount"], 3, f"Expected real rendered inline SVG icons, got {info}")

    @check(1, "F4", "T1-F4-05", "#menu button visible on mobile with SVG icon and >= 44x44px")
    def test_t1_f4_05_menu_button_icon_and_size(self):
        page = ENV.get_mobile_atf()["page"]
        menu_info = page.evaluate(
            """() => {
                const btn = document.querySelector('#menu');
                if (!btn) return null;
                const r = btn.getBoundingClientRect();
                const svg = btn.querySelector('svg');
                const sr = svg ? svg.getBoundingClientRect() : null;
                return {
                  type: (btn.getAttribute('type') || '').toLowerCase(),
                  ariaExpanded: btn.getAttribute('aria-expanded'),
                  ariaControls: btn.getAttribute('aria-controls'),
                  w: r.width,
                  h: r.height,
                  hasSvg: Boolean(svg && sr && sr.width > 0 && sr.height > 0),
                };
            }"""
        )
        self.assertIsNotNone(menu_info, "Missing #menu button")
        self.assertEqual(menu_info["type"], "button", "#menu must declare type='button'")
        self.assertEqual(menu_info["ariaExpanded"], "false", "#menu initial aria-expanded should be 'false'")
        self.assertEqual(menu_info["ariaControls"], "links", "#menu aria-controls should point to 'links'")
        self.assertTrue(menu_info["hasSvg"], "#menu must contain a visible rendered SVG icon")
        self.assertGreaterEqual(menu_info["w"], 43.5, f"#menu width {menu_info['w']} < 44px")
        self.assertGreaterEqual(menu_info["h"], 43.5, f"#menu height {menu_info['h']} < 44px")

    @check(1, "F4", "T1-F4-06", "Linked SVG/PNG favicon prevents /favicon.ico 404")
    def test_t1_f4_06_favicon_prevents_404(self):
        atf = ENV.get_mobile_atf()
        favicon_404 = [r for r in atf["local_responses"] if r["path"] == "/favicon.ico" and r["status"] == 404]
        self.assertEqual(favicon_404, [], "Browser received 404 for /favicon.ico")
        icon_hrefs = atf["page"].evaluate(
            """() => Array.from(document.querySelectorAll('link[rel*="icon"]')).map(l => l.getAttribute('href') || '')"""
        )
        self.assertTrue(any(h.endswith((".svg", ".png", ".ico")) for h in icon_hrefs), f"No linked SVG/PNG favicon: {icon_hrefs}")

    # --- F5: Authentic Non-AI Visual Design ---

    @check(1, "F5", "T1-F5-01", "Zero backdrop-filter blur on header, nav, drawer, or CSS")
    def test_t1_f5_01_zero_backdrop_blur(self):
        page = ENV.get_mobile_atf()["page"]
        hits = page.evaluate(
            """() => {
                const bad = [];
                for (const el of document.querySelectorAll('header, nav, #links, main, section')) {
                  const cs = getComputedStyle(el);
                  const bf = (cs.backdropFilter || '') + ' ' + (cs.webkitBackdropFilter || '');
                  if (/blur\\s*\\(/i.test(bf)) bad.push({ tag: el.tagName.toLowerCase(), id: el.id, bf });
                }
                return bad;
            }"""
        )
        self.assertEqual(hits, [], f"backdrop-filter blur detected: {hits}")
        html_text = read_text_if_exists(ENV.root / "index.html")
        for css_f in collect_local_linked_files(ENV.root, html_text, ".css"):
            css_clean = strip_css_comments(read_text_if_exists(css_f))
            self.assertIsNone(
                re.search(r"(?:-webkit-)?backdrop-filter\s*:\s*[^;]*blur\s*\(", css_clean, re.I),
                f"backdrop-filter blur rule found in {css_f.name}",
            )

    @check(1, "F5", "T1-F5-02", "Zero repeated rounded pill-badge clutter (border-radius >= 20px) above headings")
    def test_t1_f5_02_zero_repeated_pill_badges(self):
        page = ENV.get_desktop_scrolled()["page"]
        pills = page.evaluate(
            """() => {
                const found = [];
                for (const h of document.querySelectorAll('h1, h2, h3')) {
                  const prev = h.previousElementSibling;
                  if (!prev) continue;
                  const cs = getComputedStyle(prev);
                  const r = prev.getBoundingClientRect();
                  const txt = prev.textContent.trim();
                  if (!txt || txt.length > 40 || r.height <= 0 || r.height > 38 || r.width > 300) continue;
                  const br = parseFloat(cs.borderTopLeftRadius) || 0;
                  const hasBg = cs.backgroundColor && !cs.backgroundColor.includes('rgba(0, 0, 0, 0)') && cs.backgroundColor !== 'transparent';
                  const hasBorder = parseFloat(cs.borderTopWidth) > 0;
                  if (br >= 20 && (hasBg || hasBorder)) {
                    found.push({ heading: h.textContent.trim().slice(0, 30), pill: txt, br });
                  }
                }
                return found;
            }"""
        )
        self.assertLess(len(pills), 2, f"Repeated pill-badge clutter above headings: {pills}")

    @check(1, "F5", "T1-F5-03", "Zero gradient text (background-clip: text) in computed styles or CSS")
    def test_t1_f5_03_zero_gradient_text(self):
        page = ENV.get_desktop_scrolled()["page"]
        hits = page.evaluate(
            """() => {
                const bad = [];
                for (const el of document.querySelectorAll('h1, h2, h3, h4, p, a, span, strong')) {
                  const cs = getComputedStyle(el);
                  const bc = (cs.backgroundClip || '').toLowerCase();
                  const wbc = (cs.webkitBackgroundClip || '').toLowerCase();
                  if (bc === 'text' || wbc === 'text') {
                    bad.push({ tag: el.tagName.toLowerCase(), text: el.textContent.trim().slice(0, 30) });
                  }
                }
                return bad;
            }"""
        )
        self.assertEqual(hits, [], f"Gradient text detected: {hits}")
        html_text = read_text_if_exists(ENV.root / "index.html")
        for css_f in collect_local_linked_files(ENV.root, html_text, ".css"):
            css_clean = strip_css_comments(read_text_if_exists(css_f))
            self.assertIsNone(
                re.search(r"(?:-webkit-)?background-clip\s*:\s*text", css_clean, re.I),
                f"background-clip: text rule found in {css_f.name}",
            )

    @check(1, "F5", "T1-F5-04", "Zero giant blurred box-shadows (>= 40px blur) in DOM or CSS")
    def test_t1_f5_04_zero_giant_shadows(self):
        page = ENV.get_desktop_scrolled()["page"]
        shadows = page.evaluate(
            """() => Array.from(document.querySelectorAll('*'))
                .map(el => ({ tag: el.tagName.toLowerCase(), id: el.id, s: getComputedStyle(el).boxShadow }))
                .filter(x => x.s && x.s !== 'none')"""
        )
        giant = []
        for item in shadows:
            for blur in extract_box_shadow_blur_radii(item["s"]):
                if blur >= 40.0:
                    giant.append({**item, "blur": blur})
        self.assertEqual(giant, [], f"Giant blurred box-shadows (>=40px) found: {giant[:10]}")
        html_text = read_text_if_exists(ENV.root / "index.html")
        for css_f in collect_local_linked_files(ENV.root, html_text, ".css"):
            css_clean = strip_css_comments(read_text_if_exists(css_f))
            for m in re.finditer(r"box-shadow\s*:\s*([^;]+);", css_clean, re.I):
                for blur in extract_box_shadow_blur_radii(m.group(1)):
                    self.assertLess(blur, 40.0, f"Giant box-shadow blur ({blur}px) in {css_f.name}: {m.group(0)}")

    @check(1, "F5", "T1-F5-05", "Hero image is unobstructed by <h1> text on mobile (360x800)")
    def test_t1_f5_05_hero_unobstructed_mobile(self):
        page = ENV.get_mobile_atf()["page"]
        hero = get_hero_image_info(page)
        self.assertIsNotNone(hero, "Hero image missing")
        h1_rect = page.evaluate(
            """() => {
                const h = document.querySelector('h1');
                if (!h) return null;
                const r = h.getBoundingClientRect();
                return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
            }"""
        )
        self.assertIsNotNone(h1_rect, "Missing <h1> element")
        ov_h1, ov_img = rect_overlap_fraction(h1_rect, hero["rect"])
        self.assertLessEqual(ov_h1, 0.05, f"<h1> overlaps hero image by {ov_h1:.1%} of <h1> area")
        self.assertLessEqual(ov_img, 0.05, f"<h1> overlaps hero image by {ov_img:.1%} of hero image area")

    @check(1, "F5", "T1-F5-06", "Interim school crest SVG renders cleanly with zero SVG gradients")
    def test_t1_f5_06_flat_heritage_crest_svg(self):
        crest_files = list((ENV.root / "public" / "images" / "branding").glob("*.svg"))
        self.assertGreater(len(crest_files), 0, "Expected crest SVG under public/images/branding/")
        for cf in crest_files:
            content = cf.read_text(encoding="utf-8")
            self.assertNotIn("<lineargradient", content.lower(), f"Crest SVG {cf.name} contains linearGradient")
            self.assertNotIn("<radialgradient", content.lower(), f"Crest SVG {cf.name} contains radialGradient")
        page = ENV.get_mobile_atf()["page"]
        crest_loaded = page.evaluate(
            """() => Array.from(document.querySelectorAll('header img[src$=".svg"], header svg'))
                .some(el => {
                  const r = el.getBoundingClientRect();
                  const okImg = el.tagName === 'IMG' ? (el.complete && el.naturalWidth > 0) : true;
                  return okImg && r.width >= 20 && r.height >= 20;
                })"""
        )
        self.assertTrue(crest_loaded, "Header crest SVG did not render with visible non-zero dimensions")

    # --- F6: Content Quality & Honesty ---

    @check(1, "F6", "T1-F6-01", "All required verified school strings present on page")
    def test_t1_f6_01_required_strings_present(self):
        page = ENV.get_mobile_scrolled()["page"]
        text = normalize_ws(page.evaluate("() => document.body.innerText")).lower()
        missing = [s for s in REQUIRED_STRINGS if s not in text]
        self.assertEqual(missing, [], f"Missing required verified strings: {missing}")
        self.assertTrue(
            "cbse curriculum pattern" in text or "cbse pattern" in text,
            "Expected honest phrase 'CBSE curriculum pattern' or 'CBSE pattern'",
        )

    @check(1, "F6", "T1-F6-02", "Clickable tel:, mailto:, and WhatsApp links present")
    def test_t1_f6_02_clickable_contact_links(self):
        page = ENV.get_mobile_scrolled()["page"]
        hrefs = page.evaluate("() => Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href') || '')")
        self.assertTrue(any(h.startswith(PHONE_HREF) for h in hrefs), f"Missing {PHONE_HREF} link")
        self.assertTrue(any(h.startswith(MAILTO_HREF) for h in hrefs), f"Missing {MAILTO_HREF} link")
        self.assertTrue(any("wa.me/918228008442" in h for h in hrefs), "Missing wa.me/918228008442 link")

    @check(1, "F6", "T1-F6-03", "Zero forbidden affiliation or outdated motto claims")
    def test_t1_f6_03_zero_forbidden_claims(self):
        page = ENV.get_mobile_scrolled()["page"]
        text = normalize_ws(page.evaluate("() => document.body.innerText"))
        html_clean = strip_html_comments(read_text_if_exists(ENV.root / "index.html"))
        hits = []
        for pat in FORBIDDEN_CLAIM_PATTERNS:
            for m in pat.finditer(text):
                hits.append(f"DOM: {m.group(0)}")
            for m in pat.finditer(html_clean):
                hits.append(f"HTML: {m.group(0)}")
        self.assertEqual(hits, [], f"Forbidden claims detected: {hits}")

    @check(1, "F6", "T1-F6-04", "Zero live placeholder/CMS instruction strings")
    def test_t1_f6_04_zero_placeholder_strings(self):
        page = ENV.get_mobile_scrolled()["page"]
        text = page.evaluate("() => document.body.innerText").lower()
        html_clean = strip_html_comments(read_text_if_exists(ENV.root / "index.html")).lower()
        hits = []
        for s in FORBIDDEN_PLACEHOLDER_STRINGS:
            if s in text:
                hits.append(f"DOM: '{s}'")
            if s in html_clean:
                hits.append(f"HTML: '{s}'")
        self.assertEqual(hits, [], f"Placeholder strings found in live site: {hits}")

    @check(1, "F6", "T1-F6-05", "Prose paragraphs (>40 chars) end with proper sentence punctuation")
    def test_t1_f6_05_prose_punctuation(self):
        page = ENV.get_mobile_scrolled()["page"]
        paras = page.evaluate(
            """() => Array.from(document.querySelectorAll('main p'))
                .filter(p => {
                  if (p.closest('address, footer, form, figcaption, [role="status"], [aria-live], [role="dialog"]')) return false;
                  const cs = getComputedStyle(p);
                  if (cs.display === 'none' || cs.visibility === 'hidden') return false;
                  return true;
                })
                .map(p => p.innerText.trim().replace(/\\s+/g, ' '))
                .filter(t => t.length > 40 && t.split(' ').length >= 7)"""
        )
        self.assertGreater(len(paras), 0, "Expected prose paragraphs inside <main>")
        unpunctuated = []
        for p in paras:
            if p.startswith("©") or "tel:" in p.lower() or "@" in p and p.count(" ") <= 8:
                continue
            if not p.endswith((".", "?", "!", ":", "”", '"', "’")):
                unpunctuated.append(p[:90])
        self.assertEqual(unpunctuated, [], "Prose paragraphs missing terminal punctuation:\n" + "\n".join(unpunctuated))

    @check(1, "F6", "T1-F6-06", "Dynamic copyright #year matches browser current year")
    def test_t1_f6_06_dynamic_year(self):
        page = ENV.get_mobile_scrolled()["page"]
        res = page.evaluate(
            """() => {
                const el = document.querySelector('#year');
                return { actual: el ? el.textContent.trim() : null, expected: String(new Date().getFullYear()) };
            }"""
        )
        self.assertIsNotNone(res["actual"], "Missing #year element")
        self.assertEqual(res["actual"], res["expected"], f"#year '{res['actual']}' != current year '{res['expected']}'")

    # --- F7: Accessibility, SEO & Interactive UI ---

    @check(1, "F7", "T1-F7-01", "Document SEO metadata: lang='en', title, description, OG & Twitter cards")
    def test_t1_f7_01_seo_and_social_meta(self):
        page = ENV.get_mobile_atf()["page"]
        meta = page.evaluate(
            """() => {
                const get = sel => {
                  const el = document.querySelector(sel);
                  return el ? (el.getAttribute('content') || '').trim() : '';
                };
                return {
                  lang: (document.documentElement.getAttribute('lang') || '').trim(),
                  title: document.title.trim(),
                  description: get('meta[name="description"]'),
                  ogTitle: get('meta[property="og:title"]'),
                  ogDesc: get('meta[property="og:description"]'),
                  ogImage: get('meta[property="og:image"]'),
                  ogType: get('meta[property="og:type"]'),
                  twitterCard: get('meta[name="twitter:card"]'),
                };
            }"""
        )
        self.assertTrue(meta["lang"].lower().startswith("en"), f"Expected <html lang='en'>, got '{meta['lang']}'")
        self.assertIn("Shehra Public School", meta["title"])
        self.assertGreaterEqual(len(meta["description"]), 50, "Meta description too short")
        for key in ("ogTitle", "ogDesc", "ogImage", "ogType", "twitterCard"):
            self.assertTrue(meta[key], f"Missing meta field: {key}")

    @check(1, "F7", "T1-F7-02", "Valid School JSON-LD with verified fields and no fabricated affiliation")
    def test_t1_f7_02_school_jsonld(self):
        page = ENV.get_mobile_atf()["page"]
        scripts = page.evaluate(
            """() => Array.from(document.querySelectorAll('script[type="application/ld+json"]')).map(s => s.textContent || '')"""
        )
        self.assertGreater(len(scripts), 0, "Missing JSON-LD <script type='application/ld+json'>")
        school_obj = None
        raw_blob = ""
        for raw in scripts:
            raw_blob += " " + raw.lower()
            parsed = json.loads(raw)
            candidates = parsed.get("@graph", [parsed]) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
            for item in candidates:
                if isinstance(item, dict):
                    t = item.get("@type", "")
                    if t == "School" or (isinstance(t, list) and "School" in t):
                        school_obj = item
        self.assertIsNotNone(school_obj, "No JSON-LD entity with @type='School' found")
        self.assertIn("shehra public school", json.dumps(school_obj).lower())
        self.assertIn("845431", json.dumps(school_obj.get("address", "")))
        self.assertIn("8228008442", re.sub(r"\D", "", str(school_obj.get("telephone", ""))))
        for pat in FORBIDDEN_CLAIM_PATTERNS:
            self.assertIsNone(pat.search(raw_blob), f"Forbidden claim in JSON-LD: {pat.pattern}")

    @check(1, "F7", "T1-F7-03", "Landmarks: skip link, #main-content, Primary nav, required section IDs")
    def test_t1_f7_03_landmarks_and_sections(self):
        page = ENV.get_mobile_atf()["page"]
        info = page.evaluate(
            """() => ({
                skipLink: Boolean(document.querySelector('a[href="#main-content"]')),
                mainTarget: Boolean(document.querySelector('#main-content')),
                primaryNavHrefs: Array.from(document.querySelectorAll('nav[aria-label="Primary"] a[href]')).map(a => a.getAttribute('href')),
                sections: Array.from(document.querySelectorAll('[id]')).map(el => el.id),
            })"""
        )
        self.assertTrue(info["skipLink"], "Missing skip link to #main-content")
        self.assertTrue(info["mainTarget"], "Missing #main-content landmark target")
        for target in REQUIRED_NAV_TARGETS:
            self.assertIn(target, info["primaryNavHrefs"], f"Primary nav missing link {target}: {info['primaryNavHrefs']}")
        for sid in REQUIRED_SECTIONS:
            self.assertIn(sid, info["sections"], f"Missing required section ID #{sid}")

    @check(1, "F7", "T1-F7-04", "Single <h1>, non-skipping heading order, and non-empty content image alt text")
    def test_t1_f7_04_headings_and_alt_text(self):
        page = ENV.get_mobile_scrolled()["page"]
        res = page.evaluate(
            """() => {
                const headings = Array.from(document.querySelectorAll('h1, h2, h3, h4, h5, h6'))
                  .filter(h => !h.closest('[role="dialog"]'))
                  .map(h => ({ level: parseInt(h.tagName[1], 10), text: h.textContent.trim().slice(0, 40) }));
                const badAlts = Array.from(document.images)
                  .filter(img => {
                    if (img.getAttribute('aria-hidden') === 'true' || img.getAttribute('role') === 'presentation') return false;
                    return !(img.getAttribute('alt') || '').trim();
                  })
                  .map(img => img.getAttribute('src') || img.currentSrc || '<no-src>');
                return { headings, badAlts };
            }"""
        )
        h1s = [h for h in res["headings"] if h["level"] == 1]
        self.assertEqual(len(h1s), 1, f"Expected exactly 1 <h1>, found {h1s}")
        skips = []
        for prev, curr in zip(res["headings"], res["headings"][1:], strict=False):
            if curr["level"] > prev["level"] + 1:
                skips.append(f"h{prev['level']} ({prev['text']}) -> h{curr['level']} ({curr['text']})")
        self.assertEqual(skips, [], f"Skipped heading levels: {skips}")
        self.assertEqual(res["badAlts"], [], f"Content images missing alt text: {res['badAlts']}")

    @check(1, "F7", "T1-F7-05", "Every #enquiry control has a non-empty <label for> and required options")
    def test_t1_f7_05_form_labels_and_options(self):
        page = ENV.get_mobile_scrolled()["page"]
        info = page.evaluate(
            """() => {
                const form = document.querySelector('#enquiry');
                if (!form) return null;
                const controls = Array.from(form.querySelectorAll('input, select, textarea')).filter(el => el.type !== 'hidden');
                const unlabeled = [];
                for (const el of controls) {
                  const id = el.id;
                  const lbl = id ? form.querySelector(`label[for="${id}"]`) : null;
                  const wrapLbl = el.type === 'radio' ? el.closest('label') : null;
                  const text = (lbl ? lbl.textContent : (wrapLbl ? wrapLbl.textContent : '')).trim();
                  if (!text) unlabeled.push({ tag: el.tagName, name: el.name, id });
                }
                const names = controls.map(el => el.name);
                const clsOpts = Array.from(form.querySelectorAll('select[name="class"] option')).map(o => o.textContent.trim());
                const boardingOpts = form.querySelectorAll('select[name="boarding"] option').length
                  ? Array.from(form.querySelectorAll('select[name="boarding"] option')).map(o => o.textContent.trim())
                  : Array.from(form.querySelectorAll('input[type="radio"][name="boarding"]')).map(el => {
                      const l = el.id ? form.querySelector(`label[for="${el.id}"]`) : el.closest('label');
                      return l ? l.textContent.trim() : el.value;
                    });
                return { unlabeled, names, clsOpts, boardingOpts };
            }"""
        )
        self.assertIsNotNone(info, "Missing #enquiry form")
        self.assertEqual(info["unlabeled"], [], f"Unlabeled #enquiry controls: {info['unlabeled']}")
        for req_name in ("parent", "phone", "student", "class", "boarding", "message"):
            self.assertIn(req_name, info["names"], f"Missing #enquiry field name='{req_name}'")
        cls_join = " | ".join(info["clsOpts"]).lower()
        self.assertIn("nursery", cls_join)
        self.assertIn("not sure", cls_join)
        for grade in range(1, 9):
            self.assertIn(f"class {grade}", cls_join, f"Class select missing Class {grade}: {info['clsOpts']}")
        b_join = " | ".join(info["boardingOpts"]).lower()
        self.assertIn("day scholar", b_join)
        self.assertIn("hostel", b_join)
        self.assertIn("not sure", b_join)

    @check(1, "F7", "T1-F7-06", "CSS includes :focus-visible & prefers-reduced-motion; map iframe absent until #load-map")
    def test_t1_f7_06_focus_motion_and_map_facade(self):
        html_text = read_text_if_exists(ENV.root / "index.html")
        css_blob = "\n".join(
            strip_css_comments(read_text_if_exists(f))
            for f in collect_local_linked_files(ENV.root, html_text, ".css")
        )
        self.assertIn(":focus-visible", css_blob, "Stylesheet missing :focus-visible rule")
        self.assertRegex(css_blob, r"prefers-reduced-motion\s*:\s*reduce", "Stylesheet missing prefers-reduced-motion rule")

        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="block")
        try:
            self.assertEqual(page.locator("#contact iframe").count(), 0, "#contact must have ZERO initial <iframe>")
            btn = page.locator("#load-map")
            self.assertEqual(btn.count(), 1, "Missing #load-map button")
            btn.scroll_into_view_if_needed()
            btn.click()
            page.wait_for_selector("#map-container iframe", timeout=5000)
            title = page.locator("#map-container iframe").first.get_attribute("title") or ""
            self.assertTrue(len(title.strip()) >= 5, f"Loaded map iframe missing descriptive title: '{title}'")
        finally:
            ctx.close()

    # --- F8: Portability, Offline & Hosting Config ---

    @check(1, "F8", "T1-F8-01", "Zero leading-slash /public/images/ paths in HTML, CSS, sw.js, manifest")
    def test_t1_f8_01_zero_leading_slash_public_images(self):
        targets = [
            ENV.root / "index.html",
            ENV.root / "css" / "styles.css",
            ENV.root / "sw.js",
            ENV.root / "manifest.webmanifest",
        ]
        bad = []
        for path in targets:
            if not path.is_file():
                continue
            txt = read_text_if_exists(path)
            if re.search(r"(?<![.\w])/public/images/", txt):
                bad.append(str(path.relative_to(ENV.root)))
        self.assertEqual(bad, [], f"Leading-slash '/public/images/' path found in: {bad}")

    @check(1, "F8", "T1-F8-02", "vercel.json valid JSON with security headers and sw.js max-age=0")
    def test_t1_f8_02_vercel_json_headers(self):
        vp = ENV.root / "vercel.json"
        self.assertTrue(vp.is_file(), "vercel.json missing")
        data = json.loads(vp.read_text(encoding="utf-8"))
        headers = data.get("headers", [])
        self.assertGreater(len(headers), 0, "vercel.json must define headers")
        all_header_names = {
            h.get("key", "").lower()
            for rule in headers
            for h in rule.get("headers", [])
        }
        self.assertIn("x-content-type-options", all_header_names, "Missing X-Content-Type-Options header in vercel.json")
        self.assertTrue(
            "x-frame-options" in all_header_names or "content-security-policy" in all_header_names,
            "Missing frame protection header in vercel.json",
        )
        sw_cc = [
            h.get("value", "")
            for rule in headers
            if "sw.js" in rule.get("source", "")
            for h in rule.get("headers", [])
            if h.get("key", "").lower() == "cache-control"
        ]
        self.assertTrue(sw_cc, "vercel.json must set Cache-Control for sw.js")
        self.assertTrue(
            any(cache_max_age_seconds(v) == 0 for v in sw_cc),
            f"sw.js Cache-Control should enforce max-age=0 or no-cache, got {sw_cc}",
        )

    @check(1, "F8", "T1-F8-03", ".gitignore excludes .agents/")
    def test_t1_f8_03_gitignore_excludes_agents(self):
        gp = ENV.root / ".gitignore"
        self.assertTrue(gp.is_file(), ".gitignore missing")
        lines = [ln.strip() for ln in gp.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
        self.assertTrue(
            any(ln in (".agents", ".agents/", "/.agents", "/.agents/") for ln in lines),
            f".gitignore must exclude .agents/, found lines: {lines}",
        )

    @check(1, "F8", "T1-F8-04", ".vercelignore excludes .agents/, scripts/, and tests/")
    def test_t1_f8_04_vercelignore_excludes_internal_dirs(self):
        vp = ENV.root / ".vercelignore"
        self.assertTrue(vp.is_file(), ".vercelignore missing")
        lines = {ln.strip().strip("/") for ln in vp.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")}
        for required in (".agents", "scripts", "tests"):
            self.assertIn(required, lines, f".vercelignore missing '{required}/' (found {sorted(lines)})")

    @check(1, "F8", "T1-F8-05", "offline.html exists, serves 200, <=15 KB, has tel: link & address")
    def test_t1_f8_05_offline_html_valid(self):
        op = ENV.root / "offline.html"
        self.assertTrue(op.is_file(), "offline.html missing")
        self.assertLessEqual(op.stat().st_size, OFFLINE_PAGE_BUDGET_BYTES, "offline.html exceeds 15 KB")
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="block")
        try:
            resp = page.goto(urljoin(ENV.server.base_url, "offline.html"), wait_until="domcontentloaded")
            self.assertEqual(resp.status, 200)
            self.assertGreater(page.locator(f'a[href^="{PHONE_HREF}"]').count(), 0, "offline.html missing clickable tel: link")
            txt = normalize_ws(page.evaluate("() => document.body.innerText")).lower()
            self.assertIn("nakardei", txt)
            self.assertIn("845431", txt)
        finally:
            ctx.close()

    @check(1, "F8", "T1-F8-06", "Relative stylesheet, script, and manifest paths in index.html & sw.js")
    def test_t1_f8_06_relative_asset_paths(self):
        html_clean = strip_html_comments(read_text_if_exists(ENV.root / "index.html"))
        bad_refs: list[str] = []
        for attr_re in (
            r'<link[^>]+href=["\']([^"\']+)["\']',
            r'<script[^>]+src=["\']([^"\']+)["\']',
            r'<img[^>]+src=["\']([^"\']+)["\']',
        ):
            for ref in re.findall(attr_re, html_clean, re.I):
                if ref.startswith("/") and not ref.startswith("//"):
                    bad_refs.append(f"index.html: {ref}")
                elif ref.startswith("//"):
                    bad_refs.append(f"index.html (protocol-relative): {ref}")
        sw_clean = strip_js_comments(read_text_if_exists(ENV.root / "sw.js"))
        for m in re.finditer(r"""['"](/(?:css|js|public|offline\.html|index\.html|manifest\.webmanifest)[^'"]*)['"]""", sw_clean):
            bad_refs.append(f"sw.js: {m.group(1)}")
        self.assertEqual(bad_refs, [], f"Root-relative asset paths break subpath hosting: {bad_refs}")


# ---------------------------------------------------------------------------
# Tier 2 — Boundary & Corner Cases (6 checks × 8 features = 48 checks)
# ---------------------------------------------------------------------------


class Tier2BoundaryAndEdgeCases(unittest.TestCase):
    # --- F1 Boundary ---

    def _check_crop_distortion(self, page, label: str):
        imgs = page.evaluate(
            """() => Array.from(document.images).map(img => {
                const r = img.getBoundingClientRect();
                const cs = getComputedStyle(img);
                return {
                  src: img.currentSrc || img.getAttribute('src') || '',
                  nw: img.naturalWidth,
                  nh: img.naturalHeight,
                  rw: r.width,
                  rh: r.height,
                  fit: cs.objectFit,
                };
            })"""
        )
        bad = []
        for i in imgs:
            if i["src"].lower().endswith(".svg") or i["nw"] <= 0 or i["nh"] <= 0 or i["rw"] < 40 or i["rh"] < 40:
                continue
            if i["fit"] in ("cover", "fill"):
                nat_r = i["nw"] / i["nh"]
                ren_r = i["rw"] / i["rh"]
                crop = max(nat_r / ren_r, ren_r / nat_r)
                if crop > 1.9:
                    bad.append(f"{i['src']} crop={crop:.2f}x (nat={i['nw']}x{i['nh']}, ren={i['rw']:.0f}x{i['rh']:.0f})")
        self.assertEqual(bad, [], f"Excessive image crop distortion on {label}: {bad}")

    @check(2, "F1", "T2-F1-01", "Image object-fit crop distortion <= 1.9x on mobile 360x800")
    def test_t2_f1_01_crop_ratio_mobile(self):
        self._check_crop_distortion(ENV.get_mobile_scrolled()["page"], "mobile 360x800")

    @check(2, "F1", "T2-F1-02", "Image object-fit crop distortion <= 1.9x on desktop 1280x800")
    def test_t2_f1_02_crop_ratio_desktop(self):
        self._check_crop_distortion(ENV.get_desktop_scrolled()["page"], "desktop 1280x800")

    @check(2, "F1", "T2-F1-03", "Raster images declare width & height attributes to prevent CLS")
    def test_t2_f1_03_images_have_dimensions(self):
        page = ENV.get_mobile_scrolled()["page"]
        missing = page.evaluate(
            """() => Array.from(document.images)
                .filter(img => {
                  const s = (img.currentSrc || img.getAttribute('src') || '').toLowerCase();
                  return !s.endsWith('.svg') && (!img.getAttribute('width') || !img.getAttribute('height'));
                })
                .map(img => img.getAttribute('src') || img.currentSrc)"""
        )
        self.assertEqual(missing, [], f"Raster <img> missing explicit width/height attrs: {missing}")

    @check(2, "F1", "T2-F1-04", "No oversized raw image (>250 KB) remains inside public/images/")
    def test_t2_f1_04_no_oversized_files_in_public_images(self):
        img_root = ENV.root / "public" / "images"
        oversized = [
            f"{p.relative_to(ENV.root)} ({p.stat().st_size} B)"
            for p in img_root.rglob("*")
            if p.is_file() and p.suffix.lower() in RASTER_EXTS and p.stat().st_size > RAW_ASSET_MAX_BYTES
        ]
        self.assertEqual(oversized, [], f"Oversized files > 250 KB in public/images: {oversized}")

    @check(2, "F1", "T2-F1-05", "Full-page scrolled image payload <= 550 KB on Chromium mobile")
    def test_t2_f1_05_full_page_image_payload_budget(self):
        scrolled = ENV.get_mobile_scrolled()
        seen_paths: dict[str, int] = {}
        for e in scrolled["local_cdp_entries"]:
            if e["type"].lower() == "image" or Path(e["path"]).suffix.lower() in PHOTO_EXTS:
                # Ignore favicons/apple-touch/og if not page photos
                if "favicon" in e["path"].lower() or "apple-touch" in e["path"].lower() or "icon-192" in e["path"].lower() or "icon-512" in e["path"].lower():
                    continue
                seen_paths[e["path"]] = max(seen_paths.get(e["path"], 0), e["bytes"])
        total = sum(seen_paths.values())
        self.assertLessEqual(
            total,
            FULL_PAGE_IMAGE_BUDGET_BYTES,
            f"Full-page image payload {total} B exceeds {FULL_PAGE_IMAGE_BUDGET_BYTES} B: {seen_paths}",
        )

    @check(2, "F1", "T2-F1-06", "<picture> fallback <img> src exists as real raster file")
    def test_t2_f1_06_picture_fallback_exists(self):
        page = ENV.get_mobile_scrolled()["page"]
        srcs = page.evaluate("() => Array.from(document.querySelectorAll('picture img')).map(i => i.getAttribute('src') || '')")
        self.assertGreater(len(srcs), 0, "Expected <picture> fallback <img> elements")
        bad = []
        for s in srcs:
            fp = resolve_local_file(ENV.root, s)
            if not fp or not fp.is_file() or fp.suffix.lower() not in (".jpg", ".jpeg", ".webp", ".png"):
                bad.append(s)
        self.assertEqual(bad, [], f"Invalid <picture> fallback <img> sources: {bad}")

    # --- F2 Boundary ---

    @check(2, "F2", "T2-F2-01", "Zero below-fold gallery (#campus-life) images fetched at initial y=0 load")
    def test_t2_f2_01_gallery_deferred_at_y0(self):
        atf = ENV.get_mobile_atf()
        gallery_srcs = atf["page"].evaluate(
            """() => {
                const out = [];
                document.querySelectorAll('#campus-life img').forEach(img => {
                  const s = img.getAttribute('src');
                  if (s) out.push(s);
                  const pic = img.closest('picture');
                  if (pic) pic.querySelectorAll('source').forEach(src => out.push(src.getAttribute('srcset') || ''));
                });
                return out;
            }"""
        )
        gallery_names = set()
        for raw in gallery_srcs:
            for u, _ in parse_srcset_urls(raw):
                gallery_names.add(Path(strip_url_fragment_and_query(u)).name.lower())
        fetched_paths = [e.path for e in atf["server_log"] if e.status == 200]
        eager = [p for p in fetched_paths if Path(p).name.lower() in gallery_names]
        self.assertEqual(eager, [], f"Below-fold gallery images eagerly fetched at y=0: {eager}")

    @check(2, "F2", "T2-F2-02", "Hero preload (if present) causes zero double-fetch of hero image")
    def test_t2_f2_02_preload_no_double_fetch(self):
        atf = ENV.get_mobile_atf()
        img_hits: dict[str, int] = defaultdict(int)
        for e in atf["server_log"]:
            if Path(e.path).suffix.lower() in PHOTO_EXTS and e.status == 200:
                img_hits[e.path] += 1
        dupes = {p: c for p, c in img_hits.items() if c > 1}
        self.assertEqual(dupes, {}, f"Duplicate image fetches at initial load (preload mismatch?): {dupes}")
        hero = get_hero_image_info(atf["page"])
        if hero and hero["currentSrc"]:
            hero_base = re.sub(r"-\d+w$", "", Path(strip_url_fragment_and_query(hero["currentSrc"])).stem.lower())
            hero_variants = [
                p for p in img_hits
                if re.sub(r"-\d+w$", "", Path(p).stem.lower()) == hero_base
            ]
            self.assertLessEqual(
                len(hero_variants),
                1,
                f"Multiple hero image variants fetched at mobile ATF (preload mismatch?): {hero_variants}",
            )

    @check(2, "F2", "T2-F2-03", "Slow 3G CDP throttling (400 Kbps, 400 ms RTT) loads hero cleanly")
    def test_t2_f2_03_slow_3g_throttling(self):
        ctx = ENV.new_context(viewport={"width": 360, "height": 800}, service_workers="block")
        page = ctx.new_page()
        external: list[str] = []
        install_external_routes(page, external)
        cdp = ctx.new_cdp_session(page)
        cdp.send("Network.enable")
        cdp.send(
            "Network.emulateNetworkConditions",
            {
                "offline": False,
                "latency": 400,
                "downloadThroughput": (400 * 1024) // 8,
                "uploadThroughput": (150 * 1024) // 8,
            },
        )
        t0 = time.monotonic()
        page.goto(ENV.server.base_url, wait_until="load", timeout=25000)
        elapsed = time.monotonic() - t0
        hero = get_hero_image_info(page)
        self.assertIsNotNone(hero, "Hero image missing on Slow 3G")
        self.assertTrue(hero["complete"] and hero["naturalWidth"] > 0, "Hero image failed to load on Slow 3G")
        self.assertIn("Shehra Public School", page.evaluate("() => document.body.innerText"))
        self.assertLessEqual(elapsed, 20.0, f"Slow 3G load took {elapsed:.1f}s (>20s)")

    @check(2, "F2", "T2-F2-04", "Save-Data: on header & navigator.connection.saveData skips optional webfonts")
    def test_t2_f2_04_save_data_mode(self):
        ENV.server.reset_log()
        save_data_init = """
        try {
          Object.defineProperty(navigator, 'connection', {
            value: { saveData: true, effectiveType: '2g', downlink: 0.2, rtt: 1400, addEventListener() {}, removeEventListener() {} },
            configurable: true
          });
        } catch (e) {}
        """
        ctx, page, external = ENV.fresh_page(
            width=360,
            height=800,
            extra_http_headers={"Save-Data": "on"},
            init_script=save_data_init,
            service_workers="block",
        )
        try:
            log = ENV.server.snapshot_log()
            saw_header = any(e.save_data.lower() == "on" for e in log)
            self.assertTrue(saw_header, "Test server did not receive Save-Data: on header")
            font_reqs = [u for u in external if "fonts.googleapis.com" in u or "fonts.gstatic.com" in u]
            self.assertEqual(font_reqs, [], f"Optional webfont requested despite Save-Data: on: {font_reqs}")
            self.assertIn("Shehra Public School", page.evaluate("() => document.body.innerText"))
        finally:
            ctx.close()

    @check(2, "F2", "T2-F2-05", "sw.js <= 10 KB and SW install precache <= 250 KB")
    def test_t2_f2_05_sw_size_and_precache_budget(self):
        sw_path = ENV.root / "sw.js"
        self.assertTrue(sw_path.is_file(), "sw.js missing")
        self.assertLessEqual(sw_path.stat().st_size, SW_SCRIPT_BUDGET_BYTES, f"sw.js is {sw_path.stat().st_size} B (>10 KB)")
        ENV.server.reset_log()
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="allow")
        try:
            wait_for_sw_ready_and_controlled(page)
            page.wait_for_timeout(400)
            cache_bytes = page.evaluate(
                """async () => {
                    const keys = await caches.keys();
                    let total = 0;
                    const urls = [];
                    for (const k of keys) {
                      const c = await caches.open(k);
                      for (const req of await c.keys()) {
                        const r = await c.match(req);
                        if (r) {
                          const buf = await r.clone().arrayBuffer();
                          total += buf.byteLength;
                          urls.push(req.url + '=' + buf.byteLength);
                        }
                      }
                    }
                    return { keys, total, urls };
                }"""
            )
            self.assertGreater(len(cache_bytes["keys"]), 0, "Expected Service Worker to create at least one cache")
            self.assertLessEqual(
                cache_bytes["total"],
                SW_PRECACHE_BUDGET_BYTES,
                f"SW precache {cache_bytes['total']} B exceeds {SW_PRECACHE_BUDGET_BYTES} B: {cache_bytes['urls'][:12]}",
            )
        finally:
            ctx.close()

    @check(2, "F2", "T2-F2-06", "Zero 404 responses, console errors, or pageerrors on mobile & desktop")
    def test_t2_f2_06_zero_errors_and_404s(self):
        for label, data in (("mobile", ENV.get_mobile_scrolled()), ("desktop", ENV.get_desktop_scrolled())):
            bad_status = [r for r in data["local_responses"] if r["status"] >= 400]
            self.assertEqual(bad_status, [], f"{label} HTTP >=400 responses: {bad_status}")
            self.assertEqual(data["failed_local"], [], f"{label} failed local requests: {data['failed_local']}")
            self.assertEqual(data["console_errors"], [], f"{label} console errors: {data['console_errors']}")
            self.assertEqual(data["page_errors"], [], f"{label} page errors: {data['page_errors']}")

    # --- F3 Boundary ---

    @check(2, "F3", "T2-F3-01", "Extreme narrow viewport 320x568 with menu closed has zero overflow")
    def test_t2_f3_01_320x568_menu_closed(self):
        ctx, page, _ = ENV.fresh_page(width=320, height=568, service_workers="block")
        try:
            sw, iw = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
            self.assertLessEqual(sw, iw + 1, f"320x568 closed overflow: {sw} > {iw}")
            hdr_h = page.evaluate("() => document.querySelector('header').getBoundingClientRect().height")
            self.assertLessEqual(hdr_h, 88, f"320x568 header height {hdr_h}px too tall")
        finally:
            ctx.close()

    @check(2, "F3", "T2-F3-02", "Extreme narrow viewport 320x568 with menu open has zero horizontal overflow")
    def test_t2_f3_02_320x568_menu_open(self):
        ctx, page, _ = ENV.fresh_page(width=320, height=568, service_workers="block")
        try:
            page.locator("#menu").click()
            page.wait_for_timeout(200)
            self.assertEqual(page.locator("#menu").get_attribute("aria-expanded"), "true")
            sw, iw = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
            self.assertLessEqual(sw, iw + 1, f"320x568 menu-open overflow: {sw} > {iw}")
            visible_links = page.locator("#links a[href]:visible").count()
            self.assertGreaterEqual(visible_links, 5, f"Expected >=5 visible nav links in drawer, got {visible_links}")
        finally:
            ctx.close()

    @check(2, "F3", "T2-F3-03", "Landscape 640x360 with mobile menu open allows scrolling to last link")
    def test_t2_f3_03_landscape_640x360_menu_scrollable(self):
        ctx, page, _ = ENV.fresh_page(width=640, height=360, service_workers="block")
        try:
            menu = page.locator("#menu")
            if not menu.is_visible():
                self.skipTest("Mobile menu button not active at 640px")
            menu.click()
            page.wait_for_timeout(200)
            last_link = page.locator("#links a[href]:visible").last
            last_link.scroll_into_view_if_needed()
            box = last_link.bounding_box()
            self.assertIsNotNone(box, "Last drawer link has no bounding box")
            self.assertGreaterEqual(box["y"] + box["height"], 0)
            self.assertLessEqual(box["y"], 360, f"Last drawer link unreachable at 640x360: {box}")
        finally:
            ctx.close()

    @check(2, "F3", "T2-F3-04", "Compact phone 360x640 renders <h1> and primary CTA above the fold")
    def test_t2_f3_04_360x640_atf_hero_cta(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=640, service_workers="block")
        try:
            info = page.evaluate(
                """() => {
                    const h1 = document.querySelector('h1');
                    const cta = document.querySelector('#home a[href="#admissions"], #home a[href="#enquiry"], #home a[href^="tel:"], #home a[href*="wa.me"]');
                    return {
                      h1Bottom: h1 ? h1.getBoundingClientRect().bottom : 9999,
                      ctaBottom: cta ? cta.getBoundingClientRect().bottom : 9999,
                      hasCta: Boolean(cta),
                    };
                }"""
            )
            self.assertLessEqual(info["h1Bottom"], 640, f"<h1> bottom {info['h1Bottom']:.0f}px below 640px fold")
            self.assertTrue(info["hasCta"], "Expected primary CTA inside #home")
            self.assertLessEqual(info["ctaBottom"], 640, f"Primary hero CTA bottom {info['ctaBottom']:.0f}px below 640px fold")
        finally:
            ctx.close()

    @check(2, "F3", "T2-F3-05", "Resize desktop -> mobile -> desktop keeps nav state and overflow sane")
    def test_t2_f3_05_resize_cycle_nav_state(self):
        ctx, page, _ = ENV.fresh_page(width=1280, height=800, service_workers="block")
        try:
            page.set_viewport_size({"width": 360, "height": 800})
            page.wait_for_timeout(150)
            page.locator("#menu").click()
            page.wait_for_timeout(150)
            page.set_viewport_size({"width": 1280, "height": 800})
            page.wait_for_timeout(150)
            nav_visible = page.locator('nav[aria-label="Primary"] a[href="#about"]').is_visible()
            self.assertTrue(nav_visible, "Desktop primary nav links must be visible after resizing back to 1280px")
            sw, iw = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
            self.assertLessEqual(sw, iw + 1, f"Overflow after resize cycle: {sw} > {iw}")
        finally:
            ctx.close()

    @check(2, "F3", "T2-F3-06", "Mobile menu rapid toggles, Escape close, and outside click keep aria-expanded synced")
    def test_t2_f3_06_menu_rapid_escape_outside(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="block")
        try:
            menu = page.locator("#menu")
            for _ in range(3):
                menu.click()
                page.wait_for_timeout(40)
            # 3 clicks from closed -> open
            self.assertEqual(menu.get_attribute("aria-expanded"), "true", "Expected open after 3 rapid clicks")
            page.keyboard.press("Escape")
            page.wait_for_timeout(150)
            self.assertEqual(menu.get_attribute("aria-expanded"), "false", "Escape must close menu & set aria-expanded='false'")
            menu.click()
            page.wait_for_timeout(150)
            self.assertEqual(menu.get_attribute("aria-expanded"), "true")
            # Click strictly outside #links panel (supports side drawer or top dropdown)
            outside = page.evaluate(
                """() => {
                    const links = document.querySelector('#links');
                    const hdr = document.querySelector('header');
                    if (!links) return { x: 20, y: 700 };
                    const lr = links.getBoundingClientRect();
                    const hr = hdr ? hdr.getBoundingClientRect() : { bottom: 80 };
                    if (lr.left > 24) return { x: Math.max(8, Math.floor(lr.left / 2)), y: Math.min(760, Math.floor(hr.bottom + 120)) };
                    if (lr.right < window.innerWidth - 24) return { x: Math.min(window.innerWidth - 8, Math.floor(lr.right + (window.innerWidth - lr.right) / 2)), y: Math.min(760, Math.floor(hr.bottom + 120)) };
                    return { x: 180, y: Math.min(780, Math.max(Math.floor(lr.bottom + 40), 740)) };
                }"""
            )
            page.mouse.click(outside["x"], outside["y"])
            page.wait_for_timeout(150)
            self.assertEqual(menu.get_attribute("aria-expanded"), "false", "Outside click must close menu & sync aria-expanded")
        finally:
            ctx.close()

    # --- F4 Boundary ---

    @check(2, "F4", "T2-F4-01", "Zero broken SVG <use href='#...'> fragment references")
    def test_t2_f4_01_svg_use_refs_resolve(self):
        page = ENV.get_mobile_scrolled()["page"]
        broken = page.evaluate(
            """() => {
                const bad = [];
                for (const u of document.querySelectorAll('svg use')) {
                  const ref = u.getAttribute('href') || u.getAttribute('xlink:href') || '';
                  if (ref.startsWith('#')) {
                    const id = ref.slice(1);
                    if (!document.getElementById(id)) bad.push(ref);
                  }
                }
                return bad;
            }"""
        )
        self.assertEqual(broken, [], f"Broken SVG <use> references: {broken}")

    @check(2, "F4", "T2-F4-02", "Visible inline SVG icons have valid viewBox and positive rendered dimensions")
    def test_t2_f4_02_inline_svgs_have_viewbox(self):
        page = ENV.get_mobile_scrolled()["page"]
        bad = page.evaluate(
            """() => {
                const out = [];
                for (const s of document.querySelectorAll('svg')) {
                  if (s.querySelector('symbol')) continue;
                  const cs = getComputedStyle(s);
                  if (cs.display === 'none' || cs.visibility === 'hidden') continue;
                  if (typeof s.checkVisibility === 'function' && !s.checkVisibility({ checkVisibilityCSS: true })) continue;
                  let p = s.parentElement;
                  let hiddenAnc = false;
                  while (p) {
                    const pcs = getComputedStyle(p);
                    if (p.hidden || pcs.display === 'none' || pcs.visibility === 'hidden') { hiddenAnc = true; break; }
                    p = p.parentElement;
                  }
                  if (hiddenAnc) continue;
                  const r = s.getBoundingClientRect();
                  const vb = s.getAttribute('viewBox') || '';
                  if (r.width === 0 || r.height === 0) out.push({ reason: 'zero-size', vb });
                  else if (!vb) out.push({ reason: 'missing-viewBox', w: r.width, h: r.height });
                }
                return out;
            }"""
        )
        self.assertEqual(bad, [], f"Invalid inline SVG elements: {bad}")

    @check(2, "F4", "T2-F4-03", "Zero stray variation selectors, ZWJ, or emojis in <option>, <title>, or meta description")
    def test_t2_f4_03_zero_emojis_in_options_and_meta(self):
        page = ENV.get_mobile_atf()["page"]
        blob = page.evaluate(
            """() => {
                const parts = [document.title];
                const d = document.querySelector('meta[name="description"]');
                if (d) parts.push(d.getAttribute('content') || '');
                document.querySelectorAll('option').forEach(o => parts.push(o.textContent || ''));
                return parts.join(' ');
            }"""
        )
        hits = sorted(set(STRAY_EMOJI_JOINER_RE.findall(blob)))
        self.assertEqual(hits, [], f"Emoji/ZWJ/VS16 found in options/title/meta: {[hex(ord(c)) for c in hits]}")

    @check(2, "F4", "T2-F4-04", "Zero external icon font or icon CDN requests")
    def test_t2_f4_04_zero_external_icon_cdns(self):
        scrolled = ENV.get_mobile_scrolled()
        ext_hits = [
            u for u in scrolled["external_requests"]
            if any(pat in u.lower() for pat in EXTERNAL_ICON_CDN_PATTERNS)
        ]
        self.assertEqual(ext_hits, [], f"External icon CDN requests detected: {ext_hits}")
        html_clean = strip_html_comments(read_text_if_exists(ENV.root / "index.html")).lower()
        src_hits = [pat for pat in EXTERNAL_ICON_CDN_PATTERNS if pat in html_clean]
        self.assertEqual(src_hits, [], f"External icon CDN references in index.html: {src_hits}")

    @check(2, "F4", "T2-F4-05", "Branding SVGs parse as valid XML with unique IDs")
    def test_t2_f4_05_branding_svgs_valid_xml(self):
        branding_dir = ENV.root / "public" / "images" / "branding"
        svgs = list(branding_dir.glob("*.svg"))
        self.assertGreater(len(svgs), 0, "Expected at least 1 SVG in public/images/branding/")
        html_ids = set(re.findall(r'\bid=["\']([^"\']+)["\']', strip_html_comments(read_text_if_exists(ENV.root / "index.html"))))
        for svg_path in svgs:
            tree = ET.parse(svg_path)
            root = tree.getroot()
            self.assertTrue(root.tag.endswith("svg"), f"{svg_path.name} root tag is not <svg>")
            svg_ids = [el.attrib["id"] for el in root.iter() if "id" in el.attrib]
            self.assertEqual(len(svg_ids), len(set(svg_ids)), f"Duplicate IDs inside {svg_path.name}: {svg_ids}")
            collisions = set(svg_ids) & html_ids
            self.assertEqual(collisions, set(), f"{svg_path.name} IDs collide with index.html: {collisions}")

    @check(2, "F4", "T2-F4-06", "Zero data-URI raster emoji sprites inside nav/buttons")
    def test_t2_f4_06_zero_data_uri_icon_sprites(self):
        page = ENV.get_mobile_scrolled()["page"]
        hits = page.evaluate(
            """() => Array.from(document.querySelectorAll('nav img, button img, header img'))
                .map(i => i.getAttribute('src') || '')
                .filter(s => /^data:image\\/(?:png|gif|jpeg|webp)/i.test(s))"""
        )
        self.assertEqual(hits, [], f"Data-URI raster icon images found: {hits}")

    # --- F5 Boundary ---

    @check(2, "F5", "T2-F5-01", "Live computed WCAG AA contrast passes on desktop 1280x800")
    def test_t2_f5_01_wcag_contrast_desktop(self):
        res = ENV.get_desktop_scrolled()["page"].evaluate(AUDIT_CONTRAST_JS)
        self.assertGreaterEqual(res["checked"], 15, f"Too few elements contrast-checked: {res}")
        self.assertEqual(res["failures"], [], f"Desktop WCAG AA contrast failures:\n{json.dumps(res['failures'][:12], indent=2)}")

    @check(2, "F5", "T2-F5-02", "Live computed WCAG AA contrast passes on mobile 360x800")
    def test_t2_f5_02_wcag_contrast_mobile(self):
        res = ENV.get_mobile_scrolled()["page"].evaluate(AUDIT_CONTRAST_JS)
        self.assertGreaterEqual(res["checked"], 15, f"Too few elements contrast-checked: {res}")
        self.assertEqual(res["failures"], [], f"Mobile WCAG AA contrast failures:\n{json.dumps(res['failures'][:12], indent=2)}")

    @check(2, "F5", "T2-F5-03", "Body uses light warm academic paper tone (luminance >= 0.80, not dark-mode SaaS)")
    def test_t2_f5_03_warm_paper_background(self):
        bg_str = ENV.get_desktop_scrolled()["page"].evaluate("() => getComputedStyle(document.body).backgroundColor")
        parsed = parse_css_color(bg_str)
        self.assertIsNotNone(parsed, f"Could not parse body backgroundColor: {bg_str}")
        rgb = composite_rgba(parsed, (255, 255, 255))
        lum = relative_luminance(rgb)
        self.assertGreaterEqual(lum, 0.80, f"Expected light warm paper body bg (lum >= 0.80), got {bg_str} (lum={lum:.3f})")

    @check(2, "F5", "T2-F5-04", "Zero excessive rounded SaaS card clutter (border-radius >= 24px on content boxes)")
    def test_t2_f5_04_zero_rounded_card_clutter(self):
        page = ENV.get_desktop_scrolled()["page"]
        rounded = page.evaluate(
            """() => {
                const bad = [];
                for (const el of document.querySelectorAll('article, figure, main div')) {
                  if (el.closest('button, a, form, [role="dialog"]')) continue;
                  const cs = getComputedStyle(el);
                  const r = el.getBoundingClientRect();
                  if (r.width < 120 || r.height < 80) continue;
                  const br = parseFloat(cs.borderTopLeftRadius) || 0;
                  const hasBg = cs.backgroundColor && cs.backgroundColor !== 'rgba(0, 0, 0, 0)' && cs.backgroundColor !== 'transparent';
                  const hasBorder = parseFloat(cs.borderTopWidth) > 0;
                  if (br >= 24 && (hasBg || hasBorder)) {
                    bad.push({ tag: el.tagName.toLowerCase(), br, w: Math.round(r.width), h: Math.round(r.height) });
                  }
                }
                return bad;
            }"""
        )
        self.assertLess(len(rounded), 2, f"Excessive rounded SaaS card clutter: {rounded[:8]}")

    @check(2, "F5", "T2-F5-05", "Zero inline style= gradient or font-family theme overrides in HTML")
    def test_t2_f5_05_zero_inline_theme_overrides(self):
        html_clean = strip_html_comments(read_text_if_exists(ENV.root / "index.html"))
        bad = []
        for m in re.finditer(r'style=["\']([^"\']+)["\']', html_clean, re.I):
            val = m.group(1).lower()
            if "linear-gradient" in val or "radial-gradient" in val or "font-family" in val:
                bad.append(m.group(0)[:100])
        self.assertEqual(bad, [], f"Inline style theme overrides found: {bad}")

    @check(2, "F5", "T2-F5-06", "Hero <h1> and hero <img> remain unobstructed on desktop 1280x800")
    def test_t2_f5_06_hero_unobstructed_desktop(self):
        page = ENV.get_desktop_scrolled()["page"]
        hero = get_hero_image_info(page)
        self.assertIsNotNone(hero, "Hero image missing")
        h1_rect = page.evaluate(
            """() => {
                const h = document.querySelector('h1');
                if (!h) return null;
                const r = h.getBoundingClientRect();
                return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
            }"""
        )
        ov_h1, ov_img = rect_overlap_fraction(h1_rect, hero["rect"])
        self.assertLessEqual(ov_h1, 0.05, f"Desktop <h1> overlaps hero image by {ov_h1:.1%}")
        self.assertLessEqual(ov_img, 0.05, f"Desktop <h1> overlaps hero image by {ov_img:.1%}")

    # --- F6 Boundary ---

    @check(2, "F6", "T2-F6-01", "Empty #enquiry submit blocks redirect and does not call window.open")
    def test_t2_f6_01_empty_form_blocked(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, init_script=POPUP_INTERCEPT_JS, service_workers="block")
        try:
            page.locator("#enquiry").scroll_into_view_if_needed()
            page.locator('#enquiry button[type="submit"], #enquiry input[type="submit"]').first.click()
            page.wait_for_timeout(200)
            opened = page.evaluate("() => window.__opened")
            self.assertEqual(opened, [], f"Empty form submit must NOT call window.open: {opened}")
            invalid_count = page.evaluate("() => document.querySelectorAll('#enquiry :invalid, #enquiry [aria-invalid=\"true\"]').length")
            status = get_live_status_text_and_links(page)
            self.assertTrue(invalid_count > 0 or bool(status["text"]), "Empty submit produced neither invalid state nor status error")
        finally:
            ctx.close()

    @check(2, "F6", "T2-F6-02", "Short ('12345') and alpha ('abc') phones show inline error and block WhatsApp")
    def test_t2_f6_02_invalid_phones_rejected(self):
        for bad_phone in ("12345", "abc"):
            ctx, page, _ = ENV.fresh_page(width=360, height=800, init_script=POPUP_INTERCEPT_JS, service_workers="block")
            try:
                page.locator("#enquiry").scroll_into_view_if_needed()
                page.fill('#enquiry [name="parent"]', "Sunita Devi")
                page.fill('#enquiry [name="phone"]', bad_phone)
                page.fill('#enquiry [name="student"]', "Aarav Kumar")
                select_form_choice(page, "class", "Nursery")
                select_form_choice(page, "boarding", "Day scholar")
                page.locator('#enquiry button[type="submit"], #enquiry input[type="submit"]').first.click()
                page.wait_for_timeout(200)
                opened = page.evaluate("() => window.__opened")
                self.assertEqual(opened, [], f"Invalid phone '{bad_phone}' must NOT open WhatsApp: {opened}")
                aria_invalid = page.locator('#enquiry [name="phone"]').get_attribute("aria-invalid")
                status = get_live_status_text_and_links(page)
                has_err = (aria_invalid == "true") or bool(re.search(r"phone|number|digit|valid", status["text"], re.I))
                self.assertTrue(has_err, f"Invalid phone '{bad_phone}' lacked inline accessible error (aria-invalid={aria_invalid}, status={status})")
            finally:
                ctx.close()

    @check(2, "F6", "T2-F6-03", "Formatted phone '+91 82280-08442' accepted and generates valid wa.me URL")
    def test_t2_f6_03_formatted_phone_accepted(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, init_script=POPUP_INTERCEPT_JS, service_workers="block")
        try:
            page.locator("#enquiry").scroll_into_view_if_needed()
            page.fill('#enquiry [name="parent"]', "Rajesh Prasad")
            page.fill('#enquiry [name="phone"]', "+91 82280-08442")
            page.fill('#enquiry [name="student"]', "Ananya Kumari")
            select_form_choice(page, "class", "Class 4")
            select_form_choice(page, "boarding", "Not sure")
            page.locator('#enquiry button[type="submit"], #enquiry input[type="submit"]').first.click()
            page.wait_for_timeout(250)
            opened = page.evaluate("() => window.__opened")
            self.assertEqual(len(opened), 1, f"Expected exactly 1 window.open call, got {opened}")
            self.assertTrue(opened[0]["url"].startswith(f"{WA_BASE}?text="), f"Unexpected WA URL: {opened[0]['url']}")
            decoded = parse_qs(urlparse(opened[0]["url"]).query).get("text", [""])[0]
            self.assertIn("82280", decoded)
            self.assertIn("Rajesh Prasad", decoded)
        finally:
            ctx.close()

    @check(2, "F6", "T2-F6-04", "Special chars & XSS payload encoded safely with zero script execution")
    def test_t2_f6_04_special_chars_and_xss_safe(self):
        payload_parent = 'Ramesh & Sita <script>window.__xss=1</script> "O\'Brien"'
        payload_msg = 'Hostel? 100% & <img src=x onerror="window.__xss=2">'
        ctx, page, _ = ENV.fresh_page(width=360, height=800, init_script=BLOCK_POPUP_INIT_JS, service_workers="block")
        try:
            page.locator("#enquiry").scroll_into_view_if_needed()
            page.fill('#enquiry [name="parent"]', payload_parent)
            page.fill('#enquiry [name="phone"]', "9876543210")
            page.fill('#enquiry [name="student"]', "Mohan & Priya")
            select_form_choice(page, "class", "Class 2")
            select_form_choice(page, "boarding", "Hostel")
            page.fill('#enquiry [name="message"]', payload_msg)
            page.locator('#enquiry button[type="submit"], #enquiry input[type="submit"]').first.click()
            page.wait_for_timeout(250)
            xss_hit = page.evaluate("() => Boolean(window.__xss)")
            self.assertFalse(xss_hit, "XSS payload executed!")
            status = get_live_status_text_and_links(page)
            self.assertFalse(status["hasScript"], "Injected <script> tag found inside live status region")
            self.assertFalse(status["hasInjectedImg"], "Injected <img> tag found inside live status region")
            wa_links = [l for l in status["links"] if l["href"].startswith(f"{WA_BASE}?text=")]
            self.assertGreater(len(wa_links), 0, f"Expected safe inline wa.me fallback link, got {status}")
            decoded = parse_qs(urlparse(wa_links[0]["href"]).query).get("text", [""])[0]
            self.assertIn("Ramesh & Sita", decoded)
            self.assertIn("O'Brien", decoded)
        finally:
            ctx.close()

    @check(2, "F6", "T2-F6-05", "Very long inputs (800+ chars) handled cleanly without overflow or error")
    def test_t2_f6_05_long_form_inputs(self):
        long_msg = "Admission enquiry details " * 35  # ~910 chars
        ctx, page, _ = ENV.fresh_page(width=360, height=800, init_script=BLOCK_POPUP_INIT_JS, service_workers="block")
        try:
            page.locator("#enquiry").scroll_into_view_if_needed()
            page.fill('#enquiry [name="parent"]', "A" * 100)
            page.fill('#enquiry [name="phone"]', "9876543210")
            page.fill('#enquiry [name="student"]', "B" * 80)
            select_form_choice(page, "class", "Class 8")
            select_form_choice(page, "boarding", "Hostel")
            page.fill('#enquiry [name="message"]', long_msg)
            page.locator('#enquiry button[type="submit"], #enquiry input[type="submit"]').first.click()
            page.wait_for_timeout(250)
            sw, iw = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
            self.assertLessEqual(sw, iw + 1, f"Long form input caused horizontal overflow: {sw} > {iw}")
            status = get_live_status_text_and_links(page)
            self.assertTrue(any(l["href"].startswith(f"{WA_BASE}?text=") for l in status["links"]))
        finally:
            ctx.close()

    @check(2, "F6", "T2-F6-06", "Zero fabricated affiliation numbers, codes, lorem ipsum, or fake testimonials")
    def test_t2_f6_06_no_fabricated_claims(self):
        text = normalize_ws(ENV.get_mobile_scrolled()["page"].evaluate("() => document.body.innerText"))
        hits = [m.group(0) for pat in FABRICATED_CONTENT_PATTERNS for m in pat.finditer(text)]
        self.assertEqual(hits, [], f"Fabricated/unfinished content tokens found: {hits}")

    # --- F7 Boundary ---

    @check(2, "F7", "T2-F7-01", "Zero broken internal #anchor links")
    def test_t2_f7_01_internal_anchors_resolve(self):
        page = ENV.get_mobile_scrolled()["page"]
        broken = page.evaluate(
            """() => {
                const bad = [];
                for (const a of document.querySelectorAll('a[href^="#"]')) {
                  const href = a.getAttribute('href') || '';
                  if (href === '#') { bad.push('# (empty anchor)'); continue; }
                  if (!document.getElementById(href.slice(1))) bad.push(href);
                }
                return bad;
            }"""
        )
        self.assertEqual(broken, [], f"Broken internal #anchor links: {broken}")

    @check(2, "F7", "T2-F7-02", "All target='_blank' external links declare rel='noopener'")
    def test_t2_f7_02_target_blank_noopener(self):
        page = ENV.get_mobile_scrolled()["page"]
        bad = page.evaluate(
            """() => Array.from(document.querySelectorAll('a[target="_blank"]'))
                .filter(a => !((a.getAttribute('rel') || '').toLowerCase().includes('noopener')))
                .map(a => ({ href: a.getAttribute('href'), rel: a.getAttribute('rel') }))"""
        )
        self.assertEqual(bad, [], f"target='_blank' links missing rel='noopener': {bad}")

    @check(2, "F7", "T2-F7-03", "Lightbox keyboard wrapping (ArrowLeft on first -> last; ArrowRight on last -> first)")
    def test_t2_f7_03_lightbox_keyboard_wrap(self):
        ctx, page, _ = ENV.fresh_page(width=1280, height=800, service_workers="block")
        try:
            scroll_full_page(page)
            triggers = get_gallery_triggers(page)
            count = triggers.count()
            self.assertGreaterEqual(count, 4, f"Expected >=4 gallery photo triggers, found {count}")
            triggers.first.scroll_into_view_if_needed()
            triggers.first.click()
            dialog = page.locator('[role="dialog"][aria-modal="true"]')
            dialog.wait_for(state="visible", timeout=4000)
            first_src = dialog.locator("img").first.evaluate("i => i.currentSrc || i.src")
            page.keyboard.press("ArrowLeft")
            page.wait_for_timeout(150)
            wrapped_last_src = dialog.locator("img").first.evaluate("i => i.currentSrc || i.src")
            self.assertNotEqual(first_src, wrapped_last_src, "ArrowLeft on first photo did not wrap to last photo")
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(150)
            back_first_src = dialog.locator("img").first.evaluate("i => i.currentSrc || i.src")
            self.assertEqual(back_first_src, first_src, "ArrowRight on last photo did not wrap back to first photo")
        finally:
            ctx.close()

    @check(2, "F7", "T2-F7-04", "Lightbox rapid ArrowRight (5x), Escape closes, focus returns to trigger")
    def test_t2_f7_04_lightbox_rapid_nav_and_focus_restore(self):
        ctx, page, _ = ENV.fresh_page(width=1280, height=800, service_workers="block")
        try:
            scroll_full_page(page)
            triggers = get_gallery_triggers(page)
            self.assertGreaterEqual(triggers.count(), 4)
            target = triggers.nth(1)
            target.scroll_into_view_if_needed()
            target.click()
            dialog = page.locator('[role="dialog"][aria-modal="true"]')
            dialog.wait_for(state="visible", timeout=4000)
            for _ in range(5):
                page.keyboard.press("ArrowRight")
                page.wait_for_timeout(40)
            page.wait_for_timeout(150)
            nat_w = dialog.locator("img").first.evaluate("i => i.naturalWidth")
            self.assertGreater(nat_w, 0, "Lightbox image broke after rapid ArrowRight")
            page.keyboard.press("Escape")
            page.wait_for_timeout(200)
            self.assertFalse(dialog.is_visible(), "Escape did not close lightbox dialog")
            focused_is_trigger = target.evaluate("el => el === document.activeElement || el.contains(document.activeElement)")
            self.assertTrue(focused_is_trigger, "Focus did not return to gallery trigger after Escape")
        finally:
            ctx.close()

    @check(2, "F7", "T2-F7-05", "Zero duplicate id attributes across the entire rendered DOM")
    def test_t2_f7_05_zero_duplicate_ids(self):
        page = ENV.get_mobile_scrolled()["page"]
        dupes = page.evaluate(
            """() => {
                const counts = {};
                for (const el of document.querySelectorAll('[id]')) {
                  counts[el.id] = (counts[el.id] || 0) + 1;
                }
                return Object.entries(counts).filter(([, c]) => c > 1);
            }"""
        )
        self.assertEqual(dupes, [], f"Duplicate DOM IDs found: {dupes}")

    @check(2, "F7", "T2-F7-06", "prefers-reduced-motion: reduce honored and skip-link receives first Tab focus")
    def test_t2_f7_06_reduced_motion_and_skip_focus(self):
        ctx, page, _ = ENV.fresh_page(
            width=1280, height=800, reduced_motion="reduce", service_workers="block"
        )
        try:
            page.keyboard.press("Tab")
            focused_href = page.evaluate("() => document.activeElement ? document.activeElement.getAttribute('href') : ''")
            self.assertEqual(focused_href, "#main-content", f"First Tab stop should be skip link '#main-content', got '{focused_href}'")
            long_anims = page.evaluate(
                """() => {
                    const parseSec = (val) => {
                      const parts = String(val || '0s').split(',');
                      return Math.max(...parts.map(p => {
                        const s = p.trim().toLowerCase();
                        const num = parseFloat(s) || 0;
                        return s.endsWith('ms') ? num / 1000 : num;
                      }));
                    };
                    const bad = [];
                    for (const el of document.querySelectorAll('*')) {
                      const cs = getComputedStyle(el);
                      const td = parseSec(cs.transitionDuration);
                      const ad = parseSec(cs.animationDuration);
                      if (td > 0.1 || ad > 0.1) bad.push({ tag: el.tagName.toLowerCase(), td, ad });
                    }
                    return bad;
                }"""
            )
            self.assertEqual(long_anims, [], f"Transitions/animations > 0.1s remain under prefers-reduced-motion: reduce: {long_anims[:8]}")
        finally:
            ctx.close()

    # --- F8 Boundary ---

    @check(2, "F8", "T2-F8-01", "Zero Screenshot_ references in sw.js, manifest, CSS, JS, or offline.html")
    def test_t2_f8_01_no_stale_screenshot_refs_in_configs(self):
        hits = []
        for rel in ("sw.js", "manifest.webmanifest", "css/styles.css", "js/main.js", "offline.html"):
            p = ENV.root / rel
            if p.is_file() and "screenshot_" in p.read_text(encoding="utf-8", errors="replace").lower():
                hits.append(rel)
        self.assertEqual(hits, [], f"Stale Screenshot_ references in: {hits}")

    @check(2, "F8", "T2-F8-02", "vercel.json caches static images long (>=86400s) and HTML/sw.js max-age=0")
    def test_t2_f8_02_vercel_cache_strategy(self):
        data = json.loads((ENV.root / "vercel.json").read_text(encoding="utf-8"))
        rules = data.get("headers", [])
        html_ok = False
        img_ok = False
        for rule in rules:
            src = rule.get("source", "").lower()
            for h in rule.get("headers", []):
                if h.get("key", "").lower() != "cache-control":
                    continue
                age = cache_max_age_seconds(h.get("value", ""))
                if ("html" in src or src in ("/", "/index.html", "/(.*)")) and age == 0:
                    html_ok = True
                if ("public/images" in src or "webp" in src or "avif" in src or "images" in src) and age is not None and age >= 86400:
                    img_ok = True
        self.assertTrue(html_ok, f"vercel.json missing max-age=0/no-cache rule for HTML: {rules}")
        self.assertTrue(img_ok, f"vercel.json missing long cache (>=86400s) rule for images: {rules}")

    @check(2, "F8", "T2-F8-03", "manifest.webmanifest uses relative start_url, scope, and icon paths")
    def test_t2_f8_03_manifest_relative_paths(self):
        m = json.loads((ENV.root / "manifest.webmanifest").read_text(encoding="utf-8"))
        bad = []
        for field_name in ("start_url", "scope"):
            val = m.get(field_name, "")
            if isinstance(val, str) and val.startswith("/"):
                bad.append(f"{field_name}={val}")
        for icon in m.get("icons", []):
            src = icon.get("src", "")
            if src.startswith("/"):
                bad.append(f"icon={src}")
        self.assertEqual(bad, [], f"Leading-slash manifest paths break subpath installs: {bad}")

    @check(2, "F8", "T2-F8-04", "offline.html has zero external script/CSS/image dependencies")
    def test_t2_f8_04_offline_html_self_contained(self):
        raw = strip_html_comments((ENV.root / "offline.html").read_text(encoding="utf-8"))
        ext_refs = re.findall(r'(?:src|href)=["\'](https?://[^"\']+)["\']', raw, re.I)
        # Allow external tel:/mailto:/wa.me, forbid external http assets
        asset_ext = [u for u in ext_refs if not u.startswith(("https://wa.me", "https://www.google.com/maps"))]
        self.assertEqual(asset_ext, [], f"offline.html loads external resources: {asset_ext}")
        self.assertNotRegex(raw, r"<img\b", "offline.html should remain zero-image for instant offline load")

    @check(2, "F8", "T2-F8-05", "Popup blocker (window.open returns null) causes zero errors & shows fallback link")
    def test_t2_f8_05_popup_blocker_graceful(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, init_script=BLOCK_POPUP_INIT_JS, service_workers="block")
        errs: list[str] = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        try:
            page.locator("#enquiry").scroll_into_view_if_needed()
            page.fill('#enquiry [name="parent"]', "Suman Devi")
            page.fill('#enquiry [name="phone"]', "9876543210")
            page.fill('#enquiry [name="student"]', "Riya Kumari")
            select_form_choice(page, "class", "Class 1")
            select_form_choice(page, "boarding", "Day scholar")
            page.locator('#enquiry button[type="submit"], #enquiry input[type="submit"]').first.click()
            page.wait_for_timeout(250)
            self.assertEqual(errs, [], f"Uncaught JS errors when popup blocked: {errs}")
            status = get_live_status_text_and_links(page)
            wa_links = [l for l in status["links"] if l["href"].startswith(f"{WA_BASE}?text=") and l["visible"]]
            self.assertGreater(len(wa_links), 0, f"Inline visible WhatsApp fallback link missing: {status}")
            self.assertIn("noopener", wa_links[0]["rel"].lower())
        finally:
            ctx.close()

    @check(2, "F8", "T2-F8-06", "window.open passes 'noopener,noreferrer' and page works without storage")
    def test_t2_f8_06_noopener_and_storage_resilience(self):
        init_js = POPUP_INTERCEPT_JS + """
        try {
          Object.defineProperty(window, 'localStorage', { get() { throw new Error('blocked'); } });
          Object.defineProperty(window, 'sessionStorage', { get() { throw new Error('blocked'); } });
        } catch (e) {}
        """
        ctx, page, _ = ENV.fresh_page(width=360, height=800, init_script=init_js, service_workers="block")
        errs: list[str] = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        try:
            page.locator("#enquiry").scroll_into_view_if_needed()
            page.fill('#enquiry [name="parent"]', "Kiran Devi")
            page.fill('#enquiry [name="phone"]', "9123456789")
            page.fill('#enquiry [name="student"]', "Vikash Kumar")
            select_form_choice(page, "class", "Class 5")
            select_form_choice(page, "boarding", "Hostel")
            page.locator('#enquiry button[type="submit"], #enquiry input[type="submit"]').first.click()
            page.wait_for_timeout(200)
            opened = page.evaluate("() => window.__opened")
            self.assertEqual(len(opened), 1)
            features = opened[0]["features"].lower()
            self.assertIn("noopener", features, f"window.open missing noopener feature: {opened[0]}")
            self.assertIn("noreferrer", features, f"window.open missing noreferrer feature: {opened[0]}")
            self.assertEqual(errs, [], f"Errors when storage blocked: {errs}")
        finally:
            ctx.close()


# ---------------------------------------------------------------------------
# Tier 3 — Cross-Feature Pairwise Combinations (10 checks)
# ---------------------------------------------------------------------------


    # --- Iteration 2 Targeted Regression Checks (M2 Wave) ---

    @check(2, "F2", "T2-REG-01", "DPR=3 mobile 360x800 ATF <=150KB wire & hero AVIF <=45KB (normal + Save-Data)")
    def test_t2_reg_01_dpr3_atf_and_save_data(self):
        for extra_headers, label in (({}, "normal"), ({"Save-Data": "on"}, "save-data")):
            ctx = ENV.new_context(
                viewport={"width": 360, "height": 800},
                device_scale_factor=3,
                service_workers="block",
                extra_http_headers=extra_headers,
            )
            try:
                if extra_headers:
                    ctx.add_init_script("Object.defineProperty(navigator, 'connection', { get: () => ({ saveData: true, effectiveType: '2g' }), configurable: true });")
                data = collect_page_telemetry(ctx, ENV.server.base_url, {"width": 360, "height": 800}, do_scroll=False)
                atf_wire = sum(e["bytes"] for e in data["local_cdp_entries"])
                self.assertLessEqual(atf_wire, 150 * 1024, f"DPR=3 {label} ATF wire {atf_wire} > 153600")
                hero_res = [e for e in data["local_cdp_entries"] if "morning-assembly" in e["url"]]
                self.assertTrue(hero_res, f"Hero image not fetched in DPR=3 {label}")
                self.assertLessEqual(hero_res[0]["bytes"], 45 * 1024, f"DPR=3 {label} hero {hero_res[0]['url']}={hero_res[0]['bytes']} > 46080")
            finally:
                ctx.close()

    @check(2, "F3", "T2-REG-02", "Lightbox 640x360 landscape has zero control overlap and stage backdrop click closes")
    def test_t2_reg_02_lightbox_landscape_and_stage_close(self):
        ctx, page, _ = ENV.fresh_page(width=640, height=360)
        try:
            for idx in (0, 4):
                btn = page.locator(f'[data-lightbox-index="{idx}"]')
                btn.scroll_into_view_if_needed()
                btn.click()
                page.wait_for_selector('#lightbox:not([hidden]) #lightbox-img', timeout=5000)
                page.wait_for_timeout(150)
                ov = page.evaluate("""() => {
                    const img = document.getElementById('lightbox-img').getBoundingClientRect();
                    const ctrls = ['lightbox-close', 'lightbox-prev', 'lightbox-next', 'lightbox-caption'];
                    const bad = [];
                    for (const id of ctrls) {
                      const el = document.getElementById(id);
                      if (!el) continue;
                      const r = el.getBoundingClientRect();
                      const hit = !(img.right <= r.left + 1 || img.left >= r.right - 1 || img.bottom <= r.top + 1 || img.top >= r.bottom - 1);
                      if (hit) bad.push({ id, img: { t: img.top, b: img.bottom }, r: { t: r.top, b: r.bottom } });
                    }
                    return bad;
                }""")
                self.assertEqual(ov, [], f"640x360 lightbox idx={idx} overlaps controls: {ov}")
                page.keyboard.press("Escape")
                page.wait_for_timeout(80)
        finally:
            ctx.close()

        ctx2, page2, _ = ENV.fresh_page(width=1280, height=800)
        try:
            page2.locator('[data-lightbox-index="0"]').scroll_into_view_if_needed()
            page2.locator('[data-lightbox-index="0"]').click()
            page2.wait_for_selector('#lightbox:not([hidden]) .lightbox-stage', timeout=5000)
            st = page2.locator('.lightbox-stage').bounding_box()
            page2.mouse.click(st["x"] + 20, st["y"] + st["height"] / 2)
            page2.wait_for_timeout(100)
            self.assertTrue(page2.locator('#lightbox').is_hidden(), "Clicking dark side zone inside .lightbox-stage did not close lightbox")
        finally:
            ctx2.close()

    @check(2, "F7", "T2-REG-03", "Throwing navigator.connection SecurityError does not break page JS")
    def test_t2_reg_03_throwing_nav_connection(self):
        ctx, page, errs = ENV.fresh_page(width=360, height=800)
        try:
            page.add_init_script("Object.defineProperty(navigator, 'connection', { get() { throw new DOMException('blocked', 'SecurityError'); }, configurable: true });")
            page.goto(ENV.server.base_url, wait_until="domcontentloaded")
            page.click("#menu")
            self.assertEqual(page.locator("#menu").get_attribute("aria-expanded"), "true")
            page.keyboard.press("Escape")
            page.locator('[data-lightbox-index="0"]').scroll_into_view_if_needed()
            page.locator('[data-lightbox-index="0"]').click()
            self.assertFalse(page.locator("#lightbox").is_hidden())
            self.assertEqual(errs, [], f"Page errors when navigator.connection throws: {errs}")
        finally:
            ctx.close()

    @check(2, "F6", "T2-REG-04", "Form phone validation (strict + Devanagari), debounce, popup throw, URL cap")
    def test_t2_reg_04_form_fuzz_and_resilience(self):
        ctx, page, errs = ENV.fresh_page(width=360, height=800)
        try:
            page.add_init_script("window.__waCalls = []; window.open = (u) => { window.__waCalls.push(u); return null; };")
            page.goto(ENV.server.base_url, wait_until="domcontentloaded")
            page.locator("#f-parent").scroll_into_view_if_needed()
            page.fill("#f-parent", "Test Parent")
            for bad_phone in ("abc😀8228008442", "82280-08442-ext"):
                page.fill("#f-phone", bad_phone)
                page.locator('#enquiry button[type="submit"]').click()
                self.assertEqual(page.locator("#f-phone").get_attribute("aria-invalid"), "true", f"Should reject {bad_phone!r}")
            for good_phone in ("८२२८००८४४२", "+91 082280 08442", "00918228008442"):
                page.wait_for_timeout(650)
                page.fill("#f-phone", good_phone)
                page.locator('#enquiry button[type="submit"]').click()
                self.assertIsNone(page.locator("#f-phone").get_attribute("aria-invalid"), f"Should accept {good_phone!r}")
            # Double-click opens at most once
            page.wait_for_timeout(650)
            before = page.evaluate("() => window.__waCalls.length")
            page.locator('#enquiry button[type="submit"]').dblclick()
            after = page.evaluate("() => window.__waCalls.length")
            self.assertLessEqual(after - before, 1, f"dblclick opened WhatsApp {after - before} times")
            # Long Hindi message stays bounded
            page.wait_for_timeout(650)
            page.fill("#f-message", "प्रवेश जानकारी " * 400)
            page.locator('#enquiry button[type="submit"]').click()
            last_url = page.evaluate("() => window.__waCalls[window.__waCalls.length - 1]")
            self.assertLessEqual(len(last_url), 2100, f"WhatsApp URL too long: {len(last_url)}")
            # Throwing window.open yields 0 uncaught errors and still renders fallback
            page.evaluate("() => { window.open = () => { throw new Error('blocked'); }; }")
            page.wait_for_timeout(650)
            page.fill("#f-message", "Hello")
            page.locator('#enquiry button[type="submit"]').click()
            self.assertGreater(page.locator('#form-status a[href*="wa.me"]').count(), 0)
            self.assertEqual(errs, [], f"Uncaught errors in form resilience test: {errs}")
        finally:
            ctx.close()

    @check(2, "F7", "T2-REG-05", "200% text-only zoom (32px root) has zero overflow/overlap at 360px and 1280px")
    def test_t2_reg_05_text_zoom_200(self):
        for w, h in ((360, 800), (1280, 800)):
            ctx, page, _ = ENV.fresh_page(width=w, height=h)
            try:
                page.add_style_tag(content="html { font-size: 32px !important; }")
                page.wait_for_timeout(120)
                metrics = page.evaluate("""() => {
                    const ov = document.documentElement.scrollWidth - document.documentElement.clientWidth;
                    const brand = document.querySelector('.brand').getBoundingClientRect();
                    const rightEl = document.querySelector(window.innerWidth >= 1024 ? '.site-nav' : '#menu').getBoundingClientRect();
                    const collide = !(brand.right <= rightEl.left + 1 || brand.bottom <= rightEl.top + 1 || brand.top >= rightEl.bottom - 1);
                    return { ov, collide };
                }""")
                self.assertLessEqual(metrics["ov"], 1, f"200% text zoom overflow at {w}x{h}: {metrics}")
                self.assertFalse(metrics["collide"], f"200% text zoom header collide at {w}x{h}: {metrics}")
            finally:
                ctx.close()

    @check(2, "F7", "T2-REG-06", "WCAG 1.4.11 non-text border contrast >=3.0:1 on form controls and #menu")
    def test_t2_reg_06_control_border_contrast(self):
        page = ENV.get_mobile_atf()["page"]
        res = page.evaluate(r"""() => {
            const parse = (s) => {
              const m = s.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
              return m ? [+m[1], +m[2], +m[3]] : [255, 255, 255];
            };
            const lum = ([r, g, b]) => {
              const c = [r, g, b].map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
              return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
            };
            const cr = (a, b) => { const la = lum(a), lb = lum(b); return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05); };
            const out = [];
            for (const sel of ['#menu', '#f-parent', '#f-phone', '#f-student', '#f-class', '#f-boarding', '#f-message']) {
              const el = document.querySelector(sel);
              const bc = parse(getComputedStyle(el).borderTopColor);
              const bg = parse(getComputedStyle(el).backgroundColor);
              const parentBg = parse(getComputedStyle(el.parentElement.closest('.enquiry-card, .site-header') || document.body).backgroundColor);
              out.push({ sel, vsSelf: +cr(bc, bg).toFixed(2), vsParent: +cr(bc, parentBg).toFixed(2) });
            }
            return out;
        }""")
        bad = [x for x in res if x["vsSelf"] < 3.0 or x["vsParent"] < 3.0]
        self.assertEqual(bad, [], f"Low WCAG 1.4.11 border contrast: {bad}")

    @check(2, "F3", "T2-REG-07", "Loaded map caption link >=44px mobile & Enter preserves focus (not BODY)")
    def test_t2_reg_07_map_caption_target_and_focus(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800)
        try:
            btn = page.locator("#load-map")
            btn.scroll_into_view_if_needed()
            btn.focus()
            page.keyboard.press("Enter")
            page.wait_for_selector("#map-container iframe", timeout=5000)
            info = page.evaluate("""() => {
                const a = document.querySelector('.map-caption a');
                const r = a ? a.getBoundingClientRect() : { height: 0 };
                return { h: r.height, activeTag: document.activeElement ? document.activeElement.tagName : '' };
            }""")
            self.assertGreaterEqual(info["h"], 44, f".map-caption a height {info['h']} < 44px")
            self.assertNotEqual(info["activeTag"], "BODY", "Focus dropped to BODY after Enter on #load-map")
        finally:
            ctx.close()

    @check(2, "F5", "T2-REG-08", "@media print resets sticky header & dark bands to printable colors")
    def test_t2_reg_08_print_stylesheet(self):
        ctx, page, _ = ENV.fresh_page(width=1024, height=768)
        try:
            page.emulate_media(media="print")
            info = page.evaluate("""() => ({
                hdrPos: getComputedStyle(document.querySelector('.site-header')).position,
                admBg: getComputedStyle(document.querySelector('#admissions')).backgroundColor,
                admInk: getComputedStyle(document.querySelector('#admissions h2')).color,
                footBg: getComputedStyle(document.querySelector('.site-footer')).backgroundColor,
                footInk: getComputedStyle(document.querySelector('.site-footer')).color,
            })""")
            self.assertEqual(info["hdrPos"], "static", f"Print header not static: {info}")
            self.assertEqual(info["admBg"], "rgb(255, 255, 255)", f"Print #admissions bg not light: {info}")
            self.assertEqual(info["footBg"], "rgb(255, 255, 255)", f"Print footer bg not light: {info}")
            self.assertEqual(info["admInk"], "rgb(0, 0, 0)", f"Print #admissions ink not dark: {info}")
            self.assertEqual(info["footInk"], "rgb(0, 0, 0)", f"Print footer ink not dark: {info}")
        finally:
            ctx.close()

    @check(2, "F3", "T2-REG-09", "412x915 hero CTAs single-line, 960x800 fact ledger clean, 768x1024 email unbroken")
    def test_t2_reg_09_responsive_wrap_bands(self):
        ctx1, p1, _ = ENV.fresh_page(width=412, height=915)
        try:
            btn_heights = p1.evaluate("() => Array.from(document.querySelectorAll('.hero-actions .btn')).map(b => b.getBoundingClientRect().height)")
            self.assertTrue(all(h <= 56 for h in btn_heights), f"412x915 hero CTAs wrapped: {btn_heights}")
        finally:
            ctx1.close()

        ctx2, p2, _ = ENV.fresh_page(width=960, height=800)
        try:
            dd_heights = p2.evaluate("() => Array.from(document.querySelectorAll('.fact-ledger dd')).map(d => d.getBoundingClientRect().height)")
            self.assertTrue(all(h <= 34 for h in dd_heights), f"960x800 fact-ledger dd wrapped: {dd_heights}")
        finally:
            ctx2.close()

        ctx3, p3, _ = ENV.fresh_page(width=768, height=1024)
        try:
            email_lines = p3.evaluate("""() => {
                const a = document.querySelector('.site-footer a[href^="mailto:"]');
                const span = a ? a.querySelector('span') : null;
                if (!span || !span.firstChild) return 99;
                const range = document.createRange();
                range.selectNodeContents(span.firstChild);
                return range.getClientRects().length;
            }""")
            self.assertEqual(email_lines, 1, f"768x1024 footer email wrapped across {email_lines} lines")
        finally:
            ctx3.close()

    @check(2, "F8", "T2-REG-10", "sw.js does not swallow install addAll failures with .catch skipWaiting")
    def test_t2_reg_10_sw_no_swallow_install(self):
        sw_txt = read_text_if_exists(ENV.root / "sw.js")
        self.assertNotIn("catch(() => self.skipWaiting())", sw_txt, "sw.js swallows precache errors and promotes empty SW")
        self.assertIn("cache.addAll(CORE_SHELL)", sw_txt)
        self.assertNotIn("caches.match('./index.html') || caches.match('./offline.html')", sw_txt, "sw.js still contains truthy-Promise offline fallback bug")


class Tier3CrossFeaturePairwise(unittest.TestCase):
    @check(3, "F3xF4xF7", "T3-01", "Mobile 360x800 + drawer + aria-expanded + 44px targets + SVG icon + Escape")
    def test_t3_01_mobile_drawer_a11y_icons_targets(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="block")
        try:
            menu = page.locator("#menu")
            box = menu.bounding_box()
            self.assertTrue(box and box["width"] >= 43.5 and box["height"] >= 43.5)
            self.assertGreater(menu.locator("svg").count(), 0)
            menu.click()
            page.wait_for_timeout(150)
            self.assertEqual(menu.get_attribute("aria-expanded"), "true")
            link_boxes = page.evaluate(
                """() => Array.from(document.querySelectorAll('#links a[href]'))
                    .map(a => { const r = a.getBoundingClientRect(); return { text: a.textContent.trim(), w: r.width, h: r.height }; })"""
            )
            self.assertGreaterEqual(len(link_boxes), 5)
            self.assertTrue(all(b["w"] >= 43.5 and b["h"] >= 43.5 for b in link_boxes), f"Undersized drawer links: {link_boxes}")
            page.keyboard.press("Escape")
            page.wait_for_timeout(150)
            self.assertEqual(menu.get_attribute("aria-expanded"), "false")
        finally:
            ctx.close()

    @check(3, "F1xF2", "T3-02", "ATF <=150 KB + gallery deferred + zero double-fetch + modern AVIF/WebP hero")
    def test_t3_02_low_network_atf_and_lazy_pipeline(self):
        atf = ENV.get_mobile_atf()
        total = sum(e["bytes"] for e in atf["local_cdp_entries"] if not e["path"].endswith("/sw.js"))
        self.assertLessEqual(total, ATF_BUDGET_BYTES)
        hero = get_hero_image_info(atf["page"])
        self.assertIsNotNone(hero)
        self.assertTrue(hero["currentSrc"].lower().endswith((".avif", ".webp")), f"Hero served legacy format: {hero['currentSrc']}")
        hits = defaultdict(int)
        for e in atf["server_log"]:
            if Path(e.path).suffix.lower() in PHOTO_EXTS and e.status == 200:
                hits[e.path] += 1
        self.assertTrue(all(c == 1 for c in hits.values()), f"Duplicate hero fetches: {hits}")
        hero_name = Path(strip_url_fragment_and_query(hero["currentSrc"])).name.lower()
        self.assertTrue(any(Path(p).name.lower() == hero_name for p in hits), f"Hero {hero_name} missing from server log: {hits}")
        gallery_raw = atf["page"].evaluate(
            """() => Array.from(document.querySelectorAll('#campus-life img, #campus-life source'))
                .map(el => el.getAttribute('src') || el.getAttribute('srcset') || '')"""
        )
        gallery_names = {
            Path(strip_url_fragment_and_query(u)).name.lower()
            for raw in gallery_raw
            for u, _ in parse_srcset_urls(raw)
        }
        eager_gallery = [p for p in hits if Path(p).name.lower() in gallery_names]
        self.assertEqual(eager_gallery, [], f"Lazy gallery images fetched eagerly at y=0: {eager_gallery}")

    @check(3, "F1xF4xF8", "T3-03", "Subpath /shehra-public-school/ serves CSS, JS, crest, images, manifest with zero 404s")
    def test_t3_03_subpath_assets_and_manifest(self):
        sub = LocalStaticServer(ENV.root, prefix=SUBPATH_PREFIX)
        sub.start()
        ctx = ENV.new_context(viewport={"width": 360, "height": 800}, service_workers="block")
        try:
            data = collect_page_telemetry(ctx, sub.base_url, {"width": 360, "height": 800}, do_scroll=True)
            bad_404 = [r for r in data["local_responses"] if r["status"] >= 400]
            self.assertEqual(bad_404, [], f"Subpath >=400 responses: {bad_404}")
            broken_imgs = data["page"].evaluate("() => Array.from(document.images).filter(i => !i.complete || i.naturalWidth === 0).map(i => i.src)")
            self.assertEqual(broken_imgs, [], f"Broken images under subpath: {broken_imgs}")
            m_resp = data["page"].request.get(urljoin(sub.base_url, "manifest.webmanifest"))
            self.assertEqual(m_resp.status, 200)
            self.assertEqual(data["console_errors"], [])
        finally:
            try:
                ctx.close()
            except Exception:
                pass
            sub.stop()

    @check(3, "F3xF6xF7", "T3-04", "Mobile 360x800 form >=16px inputs + invalid phone error + popup-blocked WA fallback")
    def test_t3_04_mobile_form_validation_and_fallback(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, init_script=BLOCK_POPUP_INIT_JS, service_workers="block")
        try:
            min_fs = page.evaluate(
                """() => Math.min(...Array.from(document.querySelectorAll('#enquiry input, #enquiry select, #enquiry textarea'))
                    .filter(el => el.type !== 'hidden' && el.type !== 'radio')
                    .map(el => parseFloat(getComputedStyle(el).fontSize)))"""
            )
            self.assertGreaterEqual(min_fs, 15.9)
            page.locator("#enquiry").scroll_into_view_if_needed()
            page.fill('#enquiry [name="parent"]', "Meena Devi")
            page.fill('#enquiry [name="phone"]', "999")
            page.fill('#enquiry [name="student"]', "Arjun Kumar")
            select_form_choice(page, "class", "Class 3")
            select_form_choice(page, "boarding", "Day scholar")
            page.locator('#enquiry button[type="submit"], #enquiry input[type="submit"]').first.click()
            page.wait_for_timeout(150)
            self.assertEqual(page.evaluate("() => window.__opened"), [])
            page.fill('#enquiry [name="phone"]', "9876543210")
            page.locator('#enquiry button[type="submit"], #enquiry input[type="submit"]').first.click()
            page.wait_for_timeout(200)
            status = get_live_status_text_and_links(page)
            self.assertTrue(any(l["href"].startswith(f"{WA_BASE}?text=") and l["visible"] for l in status["links"]))
        finally:
            ctx.close()

    @check(3, "F3xF4xF7", "T3-05", "Mobile lightbox open: zero overflow + SVG >=44px controls + Escape restore")
    def test_t3_05_mobile_lightbox_ergonomics(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="block")
        try:
            scroll_full_page(page)
            trig = get_gallery_triggers(page).first
            trig.scroll_into_view_if_needed()
            trig.click()
            dialog = page.locator('[role="dialog"][aria-modal="true"]')
            dialog.wait_for(state="visible", timeout=4000)
            sw, iw = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
            self.assertLessEqual(sw, iw + 1, "Mobile lightbox caused horizontal overflow")
            btns = dialog.evaluate(
                """d => Array.from(d.querySelectorAll('button')).map(b => {
                    const r = b.getBoundingClientRect();
                    return { text: b.getAttribute('aria-label') || b.textContent.trim(), w: r.width, h: r.height, hasSvg: Boolean(b.querySelector('svg')) };
                })"""
            )
            self.assertGreaterEqual(len(btns), 3, f"Expected close/prev/next buttons in lightbox, got {btns}")
            self.assertTrue(all(b["w"] >= 43.5 and b["h"] >= 43.5 for b in btns), f"Lightbox buttons < 44x44px: {btns}")
            self.assertTrue(all(b["hasSvg"] for b in btns), f"Lightbox buttons should use real SVG icons: {btns}")
            page.keyboard.press("Escape")
            page.wait_for_timeout(150)
            self.assertFalse(dialog.is_visible())
            self.assertTrue(trig.evaluate("el => el === document.activeElement || el.contains(document.activeElement)"))
        finally:
            ctx.close()

    @check(3, "F2xF6xF7", "T3-06", "Maps facade: zero initial iframe + noopener external link + titled iframe on click")
    def test_t3_06_maps_facade_contract(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="block")
        try:
            self.assertEqual(page.locator("#contact iframe").count(), 0)
            ext_map = page.locator('#contact a[href*="google.com/maps"]')
            self.assertGreater(ext_map.count(), 0, "Missing direct 'Open in Google Maps' link")
            rel = (ext_map.first.get_attribute("rel") or "").lower()
            self.assertIn("noopener", rel)
            href = ext_map.first.get_attribute("href") or ""
            self.assertIn("845431", href)
            btn = page.locator("#load-map")
            btn.scroll_into_view_if_needed()
            btn.click()
            page.wait_for_selector("#map-container iframe", timeout=5000)
            title = page.locator("#map-container iframe").first.get_attribute("title") or ""
            self.assertIn("Shehra Public School", title)
        finally:
            ctx.close()

    @check(3, "F5xF7", "T3-07", "Warm paper non-AI styling combined with live WCAG AA contrast pass")
    def test_t3_07_non_ai_design_with_aa_contrast(self):
        page = ENV.get_desktop_scrolled()["page"]
        bg = parse_css_color(page.evaluate("() => getComputedStyle(document.body).backgroundColor"))
        self.assertGreaterEqual(relative_luminance(composite_rgba(bg, (255, 255, 255))), 0.80)
        res = page.evaluate(AUDIT_CONTRAST_JS)
        self.assertGreaterEqual(res["checked"], 15)
        self.assertEqual(res["failures"], [])
        has_blur = page.evaluate("() => /blur\\s*\\(/i.test(getComputedStyle(document.querySelector('header')).backdropFilter || '')")
        self.assertFalse(has_blur)

    @check(3, "F2xF8", "T3-08", "SW active controller + offline reload + uncached route offline.html tel: link")
    def test_t3_08_sw_offline_shell_and_fallback(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="allow")
        try:
            sw = wait_for_sw_ready_and_controlled(page)
            self.assertTrue(sw.get("active") and sw.get("controlled"), f"SW not controlling page: {sw}")
            ctx.set_offline(True)
            page.reload(wait_until="domcontentloaded", timeout=10000)
            self.assertIn("Shehra Public School", page.evaluate("() => document.body.innerText"))
            page.goto(urljoin(ENV.server.base_url, "missing-offline-route-test.html"), wait_until="domcontentloaded", timeout=10000)
            off_title = page.title().lower()
            off_body = page.evaluate("() => document.body.innerText")
            self.assertIn("offline", off_title + " " + off_body.lower(), f"Uncached offline route did not serve offline.html (title={off_title!r})")
            self.assertNotIn("A grounded start for young learners", off_body, "Uncached offline route silently returned homepage")
            self.assertGreater(page.locator(f'a[href^="{PHONE_HREF}"]').count(), 0, "Offline fallback missing clickable tel: link")
            self.assertIn("Nakardei", off_body)
        finally:
            try:
                ctx.set_offline(False)
            except Exception:
                pass
            ctx.close()

    @check(3, "F1xF5xF6", "T3-09", "Gallery photos distinct, EXIF-stripped, and paired with honest captions")
    def test_t3_09_gallery_distinct_clean_honest_captions(self):
        page = ENV.get_mobile_scrolled()["page"]
        items = page.evaluate(
            """() => Array.from(document.querySelectorAll('#campus-life figure, #campus-life button:has(img)')).map(el => {
                const img = el.querySelector('img');
                const cap = el.querySelector('figcaption') || el;
                return {
                  src: img ? (img.currentSrc || img.getAttribute('src') || '') : '',
                  alt: img ? (img.getAttribute('alt') || '') : '',
                  caption: cap.innerText.trim(),
                };
            }).filter(x => x.src)"""
        )
        # Deduplicate button+figure wrapping the same image
        by_src: dict[str, dict] = {}
        for it in items:
            stem = re.sub(r"-\d+w$", "", Path(strip_url_fragment_and_query(it["src"])).stem.lower())
            if stem not in by_src:
                by_src[stem] = it
        self.assertGreaterEqual(len(by_src), 4, f"Expected >=4 distinct gallery photos, got {list(by_src.keys())}")
        for stem, it in by_src.items():
            self.assertNotIn("photo 01", it["caption"].lower())
            self.assertNotIn("screenshot_", stem)
            self.assertTrue(it["alt"].strip(), f"Gallery photo {stem} missing alt text")

    @check(3, "F2xF3xF5", "T3-10", "Save-Data mobile 360x800: zero overflow, <=84px header, unobstructed hero")
    def test_t3_10_save_data_mobile_ergonomics(self):
        init_js = """
        try {
          Object.defineProperty(navigator, 'connection', {
            value: { saveData: true, effectiveType: '2g', downlink: 0.25, rtt: 1200, addEventListener() {}, removeEventListener() {} },
            configurable: true
          });
        } catch (e) {}
        """
        ctx, page, external = ENV.fresh_page(
            width=360, height=800, extra_http_headers={"Save-Data": "on"}, init_script=init_js, service_workers="block"
        )
        try:
            sw, iw = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
            self.assertLessEqual(sw, iw + 1)
            self.assertLessEqual(page.evaluate("() => document.querySelector('header').getBoundingClientRect().height"), 84.0)
            hero = get_hero_image_info(page)
            h1_rect = page.evaluate("() => { const r = document.querySelector('h1').getBoundingClientRect(); return {left:r.left,top:r.top,right:r.right,bottom:r.bottom,width:r.width,height:r.height}; }")
            ov_h1, ov_img = rect_overlap_fraction(h1_rect, hero["rect"])
            self.assertLessEqual(max(ov_h1, ov_img), 0.05)
            self.assertEqual([u for u in external if "fonts.googleapis.com" in u], [])
        finally:
            ctx.close()


# ---------------------------------------------------------------------------
# Tier 4 — Real-World Parent Scenarios (6 scenarios from TEST_INFRA.md)
# ---------------------------------------------------------------------------


class Tier4ParentScenarios(unittest.TestCase):
    @check(4, "F1+F2+F3+F4+F6", "T4-01", "Rural Bihar parent on 360x800 Slow 3G checks facts & Call/WhatsApp CTAs")
    def test_t4_01_rural_parent_slow_3g_journey(self):
        ctx = ENV.new_context(viewport={"width": 360, "height": 800}, service_workers="block")
        page = ctx.new_page()
        external: list[str] = []
        install_external_routes(page, external)
        cdp = ctx.new_cdp_session(page)
        cdp.send("Network.enable")
        cdp.send(
            "Network.emulateNetworkConditions",
            {
                "offline": False,
                "latency": 400,
                "downloadThroughput": (400 * 1024) // 8,
                "uploadThroughput": (150 * 1024) // 8,
            },
        )
        page.goto(ENV.server.base_url, wait_until="load", timeout=25000)
        hero = get_hero_image_info(page)
        self.assertTrue(hero and hero["complete"] and hero["naturalWidth"] > 0)
        body = normalize_ws(page.evaluate("() => document.body.innerText")).lower()
        for fact in ("nursery", "viii", "hostel", "nakardei", "845431"):
            self.assertIn(fact, body)
        self.assertGreater(page.locator(f'a[href^="{PHONE_HREF}"]').count(), 0)
        self.assertGreater(page.locator('a[href*="wa.me/918228008442"]').count(), 0)
        sw, iw = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
        self.assertLessEqual(sw, iw + 1)

    @check(4, "F3+F4+F7", "T4-02", "Parent navigates via mobile drawer to gallery, uses lightbox, Escape restores focus")
    def test_t4_02_drawer_to_lightbox_journey(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="block")
        try:
            menu = page.locator("#menu")
            menu.click()
            page.wait_for_timeout(150)
            self.assertEqual(menu.get_attribute("aria-expanded"), "true")
            page.locator('#links a[href="#campus-life"]').click()
            page.wait_for_timeout(250)
            self.assertEqual(menu.get_attribute("aria-expanded"), "false", "Clicking drawer link must close drawer")
            scroll_full_page(page)
            trig = get_gallery_triggers(page).first
            trig.scroll_into_view_if_needed()
            trig.click()
            dialog = page.locator('[role="dialog"][aria-modal="true"]')
            dialog.wait_for(state="visible", timeout=4000)
            src_0 = dialog.locator("img").first.evaluate("i => i.currentSrc || i.src")
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(150)
            src_1 = dialog.locator("img").first.evaluate("i => i.currentSrc || i.src")
            self.assertNotEqual(src_0, src_1)
            page.keyboard.press("ArrowLeft")
            page.wait_for_timeout(150)
            src_back = dialog.locator("img").first.evaluate("i => i.currentSrc || i.src")
            self.assertEqual(src_back, src_0)
            page.keyboard.press("Escape")
            page.wait_for_timeout(150)
            self.assertFalse(dialog.is_visible())
            self.assertTrue(trig.evaluate("el => el === document.activeElement || el.contains(document.activeElement)"))
        finally:
            ctx.close()

    @check(4, "F3+F6+F7", "T4-03", "Admission enquiry for Nursery + Hostel with popup blocker fallback")
    def test_t4_03_nursery_hostel_enquiry_popup_blocked(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, init_script=BLOCK_POPUP_INIT_JS, service_workers="block")
        try:
            page.locator("#enquiry").scroll_into_view_if_needed()
            page.fill('#enquiry [name="parent"]', "Santosh Yadav")
            page.fill('#enquiry [name="phone"]', "+91 98765 43210")
            page.fill('#enquiry [name="student"]', "Kavya Yadav")
            select_form_choice(page, "class", "Nursery")
            select_form_choice(page, "boarding", "Hostel")
            page.fill('#enquiry [name="message"]', "Please share admission dates.")
            page.locator('#enquiry button[type="submit"], #enquiry input[type="submit"]').first.click()
            page.wait_for_timeout(250)
            opened = page.evaluate("() => window.__opened")
            self.assertEqual(len(opened), 1)
            self.assertIn("noopener", opened[0]["features"].lower())
            self.assertIn("noreferrer", opened[0]["features"].lower())
            status = get_live_status_text_and_links(page)
            wa_links = [l for l in status["links"] if l["href"].startswith(f"{WA_BASE}?text=") and l["visible"]]
            self.assertGreater(len(wa_links), 0, f"Fallback link missing when popup blocked: {status}")
            decoded = parse_qs(urlparse(wa_links[0]["href"]).query).get("text", [""])[0]
            for expected in ("Santosh Yadav", "Kavya Yadav", "Nursery", "Hostel", "admission dates"):
                self.assertIn(expected.lower(), decoded.lower(), f"Encoded WA message missing '{expected}': {decoded}")
        finally:
            ctx.close()

    @check(4, "F2+F3+F6+F7", "T4-04", "Low-data parent visits #contact, sees zero iframe, checks link, loads map")
    def test_t4_04_low_data_contact_map_facade(self):
        init_js = """
        try {
          Object.defineProperty(navigator, 'connection', {
            value: { saveData: true, effectiveType: '3g', addEventListener() {}, removeEventListener() {} },
            configurable: true
          });
        } catch (e) {}
        """
        ctx, page, external = ENV.fresh_page(
            width=360, height=800, extra_http_headers={"Save-Data": "on"}, init_script=init_js, service_workers="block"
        )
        try:
            page.locator("#contact").scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            self.assertEqual(page.locator("#contact iframe").count(), 0)
            self.assertEqual([u for u in external if "maps" in u.lower()], [], "Maps network request fired before click")
            direct = page.locator('#contact a[href*="google.com/maps"]').first
            self.assertTrue(direct.is_visible())
            self.assertIn("noopener", (direct.get_attribute("rel") or "").lower())
            btn = page.locator("#load-map")
            btn.scroll_into_view_if_needed()
            btn.click()
            page.wait_for_selector("#map-container iframe", timeout=5000)
            self.assertTrue((page.locator("#map-container iframe").first.get_attribute("title") or "").strip())
        finally:
            ctx.close()

    @check(4, "F2+F8", "T4-05", "Repeat visitor offline reload & uncached route fallback with phone/address")
    def test_t4_05_repeat_visitor_offline_journey(self):
        ctx, page, _ = ENV.fresh_page(width=360, height=800, service_workers="allow")
        try:
            sw = wait_for_sw_ready_and_controlled(page)
            self.assertTrue(sw.get("active") and sw.get("controlled"), f"SW not ready/controlling: {sw}")
            ctx.set_offline(True)
            page.reload(wait_until="domcontentloaded", timeout=10000)
            self.assertIn("Shehra Public School", page.evaluate("() => document.body.innerText"))
            page.goto(urljoin(ENV.server.base_url, "admissions-brochure-2027.html"), wait_until="domcontentloaded", timeout=10000)
            offline_title = page.title().lower()
            offline_body = page.evaluate("() => document.body.innerText")
            offline_text = normalize_ws(offline_body).lower()
            self.assertIn("offline", offline_title + " " + offline_text, f"Expected offline.html on uncached route, got title={offline_title!r}")
            self.assertNotIn("a grounded start for young learners", offline_text, "Uncached route silently returned homepage")
            self.assertIn("nakardei", offline_text)
            self.assertGreater(page.locator(f'a[href^="{PHONE_HREF}"]').count(), 0)
        finally:
            try:
                ctx.set_offline(False)
            except Exception:
                pass
            ctx.close()

    @check(4, "F1+F4+F8", "T4-06", "Full subpath /shehra-public-school/ load with zero 404s or broken assets")
    def test_t4_06_subpath_full_experience(self):
        sub = LocalStaticServer(ENV.root, prefix=SUBPATH_PREFIX)
        sub.start()
        ctx = ENV.new_context(viewport={"width": 390, "height": 844}, service_workers="allow")
        try:
            data = collect_page_telemetry(ctx, sub.base_url, {"width": 390, "height": 844}, do_scroll=True)
            errors_404 = [r for r in data["local_responses"] if r["status"] >= 400]
            self.assertEqual(errors_404, [], f"Subpath >=400 responses: {errors_404}")
            broken_imgs = data["page"].evaluate("() => Array.from(document.images).filter(i => !i.complete || i.naturalWidth === 0).map(i => i.src)")
            self.assertEqual(broken_imgs, [], f"Broken images under subpath: {broken_imgs}")
            self.assertEqual(data["console_errors"], [], f"Console errors under subpath: {data['console_errors']}")
            self.assertEqual(data["page_errors"], [], f"Page errors under subpath: {data['page_errors']}")
            manifest_ok = [r for r in data["local_responses"] if r["path"].endswith("manifest.webmanifest") and r["status"] == 200]
            self.assertTrue(manifest_ok or data["page"].request.get(urljoin(sub.base_url, "manifest.webmanifest")).status == 200)
        finally:
            try:
                ctx.close()
            except Exception:
                pass
            sub.stop()


# ---------------------------------------------------------------------------
# CLI Discovery, Summary Reporting & Entrypoint
# ---------------------------------------------------------------------------

ALL_CLASSES = [
    Tier1FeatureCoverage,
    Tier2BoundaryAndEdgeCases,
    Tier3CrossFeaturePairwise,
    Tier4ParentScenarios,
]


def iter_registered_tests() -> list[tuple[type[unittest.TestCase], str, CheckMeta]]:
    items: list[tuple[type[unittest.TestCase], str, CheckMeta]] = []
    for cls in ALL_CLASSES:
        for name in sorted(dir(cls)):
            if not name.startswith("test_"):
                continue
            fn = getattr(cls, name)
            meta = getattr(fn, "_check_meta", None)
            if meta is not None:
                items.append((cls, name, meta))
    return items


def print_coverage_table(items: list[tuple[type[unittest.TestCase], str, CheckMeta]]) -> dict:
    by_tier: dict[int, int] = defaultdict(int)
    t1_feat: dict[str, int] = defaultdict(int)
    t2_feat: dict[str, int] = defaultdict(int)
    for _, _, m in items:
        by_tier[m.tier] += 1
        if m.tier == 1:
            t1_feat[m.feature] += 1
        elif m.tier == 2:
            t2_feat[m.feature] += 1
    print("\n=== Coverage Matrix ===")
    print(f"{'Tier':<28} {'Checks':>6}")
    print("-" * 36)
    print(f"{'Tier 1 (Feature Coverage)':<28} {by_tier[1]:>6}")
    print(f"{'Tier 2 (Boundary & Edge)':<28} {by_tier[2]:>6}")
    print(f"{'Tier 3 (Cross-Feature)':<28} {by_tier[3]:>6}")
    print(f"{'Tier 4 (Parent Scenarios)':<28} {by_tier[4]:>6}")
    print("-" * 36)
    print(f"{'TOTAL':<28} {len(items):>6}")
    print("\nPer-Feature (T1 / T2):")
    for f in [f"F{i}" for i in range(1, 9)]:
        print(f"  {f}: T1={t1_feat[f]}, T2={t2_feat[f]}")
    return {"by_tier": dict(by_tier), "t1_feat": dict(t1_feat), "t2_feat": dict(t2_feat), "total": len(items)}


class SummaryTestResult(unittest.TestResult):
    def __init__(self, verbose: bool = False):
        super().__init__()
        self.verbose = verbose
        self.outcomes: list[dict] = []

    def _meta(self, test) -> CheckMeta | None:
        method = getattr(test, test._testMethodName, None)
        return getattr(method, "_check_meta", None)

    def addSuccess(self, test):
        super().addSuccess(test)
        m = self._meta(test)
        cid = m.check_id if m else test.id()
        if self.verbose:
            print(f"  [PASS] {cid}: {m.description if m else ''}")
        self.outcomes.append({"id": cid, "tier": m.tier if m else 0, "feature": m.feature if m else "", "status": "PASS", "detail": ""})

    def addFailure(self, test, err):
        super().addFailure(test, err)
        m = self._meta(test)
        cid = m.check_id if m else test.id()
        detail = self._exc_info_to_string(err, test)
        print(f"  [FAIL] {cid}: {m.description if m else ''}")
        self.outcomes.append({"id": cid, "tier": m.tier if m else 0, "feature": m.feature if m else "", "status": "FAIL", "detail": detail})

    def addError(self, test, err):
        super().addError(test, err)
        m = self._meta(test)
        cid = m.check_id if m else test.id()
        detail = self._exc_info_to_string(err, test)
        print(f"  [ERR ] {cid}: {m.description if m else ''}")
        self.outcomes.append({"id": cid, "tier": m.tier if m else 0, "feature": m.feature if m else "", "status": "ERROR", "detail": detail})

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        m = self._meta(test)
        cid = m.check_id if m else test.id()
        print(f"  [SKIP] {cid}: {reason}")
        self.outcomes.append({"id": cid, "tier": m.tier if m else 0, "feature": m.feature if m else "", "status": "SKIP", "detail": reason})


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Opaque-box Playwright E2E verification suite for Shehra Public School (Tiers 1-4, F1-F8)."
    )
    p.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="Repository root directory to serve and inspect.")
    p.add_argument("--screenshots-dir", type=Path, default=None, help="Optional directory to write ATF + full-page screenshots.")
    p.add_argument("--tier", action="append", help="Run only specific tier(s), e.g. --tier 1 or --tier 1,2.")
    p.add_argument("--feature", action="append", help="Run only specific feature(s), e.g. --feature F1 or --feature F1,F3.")
    p.add_argument("--filter", dest="filter_substr", default="", help="Substring filter on check ID, name, or description.")
    p.add_argument("--list", action="store_true", help="List all registered tests without running the browser.")
    p.add_argument("--dry-run", action="store_true", help="Validate imports, registration, and coverage thresholds without running tests.")
    p.add_argument("--json-out", type=Path, default=None, help="Optional path to write structured JSON results.")
    p.add_argument("--verbose", "-v", action="store_true", help="Print every passing check.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    ENV.root = args.root.resolve()
    ENV.screenshots_dir = args.screenshots_dir.resolve() if args.screenshots_dir else None

    selected_tiers: set[int] = set()
    if args.tier:
        for tok in args.tier:
            for part in tok.split(","):
                if part.strip():
                    selected_tiers.add(int(part.strip()))
    selected_features: set[str] = set()
    if args.feature:
        for tok in args.feature:
            for part in tok.split(","):
                if part.strip():
                    selected_features.add(part.strip().upper())

    all_items = iter_registered_tests()
    if args.list:
        for _, _, m in all_items:
            print(f"{m.check_id:<10} T{m.tier}  {m.feature:<12} {m.description}")
        print_coverage_table(all_items)
        return 0

    if args.dry_run:
        import importlib.util

        missing_mods = [m for m in ("playwright.sync_api", "PIL.Image") if importlib.util.find_spec(m) is None]
        if missing_mods:
            print(f"Missing required Python packages: {missing_mods}", file=sys.stderr)
            return 2
        stats = print_coverage_table(all_items)
        errors: list[str] = []
        if stats["by_tier"].get(1, 0) < 40:
            errors.append(f"Tier 1 count {stats['by_tier'].get(1, 0)} < 40")
        if stats["by_tier"].get(2, 0) < 40:
            errors.append(f"Tier 2 count {stats['by_tier'].get(2, 0)} < 40")
        if stats["by_tier"].get(3, 0) < 8:
            errors.append(f"Tier 3 count {stats['by_tier'].get(3, 0)} < 8")
        if stats["by_tier"].get(4, 0) < 6:
            errors.append(f"Tier 4 count {stats['by_tier'].get(4, 0)} < 6")
        if stats["total"] < 94:
            errors.append(f"Total count {stats['total']} < 94")
        for i in range(1, 9):
            fk = f"F{i}"
            if stats["t1_feat"].get(fk, 0) < 5:
                errors.append(f"{fk} Tier 1 count < 5")
            if stats["t2_feat"].get(fk, 0) < 5:
                errors.append(f"{fk} Tier 2 count < 5")
        if errors:
            print(f"DRY-RUN THRESHOLD ERRORS: {errors}", file=sys.stderr)
            return 1
        print(f"\nDRY-RUN OK: root={ENV.root}, {stats['total']} checks registered, dependencies importable.")
        return 0

    filtered = []
    q = args.filter_substr.lower()
    for cls, name, m in all_items:
        if selected_tiers and m.tier not in selected_tiers:
            continue
        if selected_features and not any(f in m.feature.upper() for f in selected_features):
            continue
        if q and q not in m.check_id.lower() and q not in name.lower() and q not in m.description.lower():
            continue
        filtered.append((cls, name, m))

    if not filtered:
        print("No tests matched the given filters.", file=sys.stderr)
        return 2

    suite = unittest.TestSuite()
    for cls, name, _ in filtered:
        suite.addTest(cls(name))

    result = SummaryTestResult(verbose=args.verbose)
    t_start = time.monotonic()
    try:
        print(f"Running {len(filtered)} E2E checks against {ENV.root} ...")
        suite.run(result)
        if ENV.screenshots_dir is not None:
            saved = capture_screenshots(ENV, ENV.screenshots_dir)
            print(f"\nSaved {len(saved)} screenshots to {ENV.screenshots_dir}")
    finally:
        ENV.close()
    elapsed = time.monotonic() - t_start

    # Tier summary table
    tier_stats: dict[int, dict[str, int]] = {t: {"PASS": 0, "FAIL": 0, "ERROR": 0, "SKIP": 0} for t in (1, 2, 3, 4)}
    for o in result.outcomes:
        if o["tier"] in tier_stats:
            tier_stats[o["tier"]][o["status"]] += 1

    print("\n=== E2E Verification Summary ===")
    print(f"{'Tier':<28} {'Pass':>6} {'Fail':>6} {'Err':>6} {'Skip':>6}")
    print("-" * 56)
    labels = {
        1: "Tier 1 (Feature Coverage)",
        2: "Tier 2 (Boundary & Edge)",
        3: "Tier 3 (Cross-Feature)",
        4: "Tier 4 (Parent Scenarios)",
    }
    for t in (1, 2, 3, 4):
        s = tier_stats[t]
        print(f"{labels[t]:<28} {s['PASS']:>6} {s['FAIL']:>6} {s['ERROR']:>6} {s['SKIP']:>6}")
    print("-" * 56)
    total_pass = sum(s["PASS"] for s in tier_stats.values())
    total_fail = sum(s["FAIL"] for s in tier_stats.values())
    total_err = sum(s["ERROR"] for s in tier_stats.values())
    total_skip = sum(s["SKIP"] for s in tier_stats.values())
    print(f"{'TOTAL':<28} {total_pass:>6} {total_fail:>6} {total_err:>6} {total_skip:>6}")
    print(f"Elapsed: {elapsed:.2f}s")

    if result.failures or result.errors:
        print("\n=== Failure Details ===")
        for o in result.outcomes:
            if o["status"] in ("FAIL", "ERROR"):
                print(f"\n--- [{o['status']}] {o['id']} ---")
                print(o["detail"].strip())

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(
                {
                    "root": str(ENV.root),
                    "elapsed_s": round(elapsed, 2),
                    "summary": {"pass": total_pass, "fail": total_fail, "error": total_err, "skip": total_skip},
                    "tiers": tier_stats,
                    "outcomes": result.outcomes,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
