"""F95zone thread download-section parser.

Fetches ONLY authenticated thread HTML pages (`/threads/<id>/`) using the
user's session cookie from `provider_auth.json` — never solves or bypasses
Cloudflare challenges or `/dl/` anti-bot countdown gates.
"""
from __future__ import annotations

import html
from html.parser import HTMLParser
import json
import os
import re
import threading
import time
import urllib.parse

from . import paths
from .providers import auth, base, f95zone

THREAD_CACHE_TTL = 1800.0  # 30 minutes
THREAD_MIN_INTERVAL = 2.0  # conservative dedicated pacing for heavy OP HTML pages
_CF_COOLDOWN_SECONDS = 20.0

_THREAD_CACHE_LOCK = threading.Lock()
_THREAD_CACHE: dict[str, tuple[float, dict]] = {}
_THREAD_PACE_LOCK = threading.Lock()
_THREAD_LAST_REQ = 0.0
_CF_COOLDOWN_UNTIL = 0.0

_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_EVENTS: dict[str, threading.Event] = {}
_INFLIGHT_RESULTS: dict[str, dict] = {}

_FIRST_POST_RE = re.compile(
    r'<article[^>]*class="message-body[^"]*"[^>]*>(.*?)</article>',
    re.DOTALL | re.IGNORECASE,
)
_FAVICON_HOST_RE = re.compile(r"/ip3/([^/\"'&?)]+)\.ico", re.IGNORECASE)
_VERSION_FIELD_RE = re.compile(r"\bVersion\s*[:]\s*([^\r\n<]{1,64})", re.IGNORECASE)
_PASSWORD_HINT_RE = re.compile(
    r"(?:pass(?:word)?|pw)\s*[:=]\s*([^\s<\"'&]{2,48})",
    re.IGNORECASE,
)
_ARCHIVE_EXT_RE = re.compile(r"\.(?:zip|7z|rar|tar(?:\.(?:gz|bz2|xz|zst))?|tgz|tbz2|txz)(?:[?#]|$)", re.IGNORECASE)

_HOST_LABELS: dict[str, tuple[str, bool, int]] = {
    # domain_substr: (display_name, host_supported, priority_rank)
    "gofile.io": ("Gofile", True, 0),
    "pixeldrain.com": ("Pixeldrain", True, 1),
    "buzzheavier.com": ("Buzzheavier", True, 2),
    "bzzhr.to": ("Buzzheavier", True, 2),
    "mediafire.com": ("MediaFire", True, 3),
    "drive.google.com": ("Google Drive", True, 4),
    "drive.usercontent.google.com": ("Google Drive", True, 4),
    "uploadnow.io": ("Uploadnow", False, 5),
    "github.com": ("GitHub", True, 6),
    "archive.org": ("Archive.org", True, 7),
    "huggingface.co": ("Hugging Face", True, 8),
    "workupload.com": ("Workupload", False, 9),
    "mega.nz": ("MEGA", False, 10),
    "datanodes.to": ("Datanodes", False, 11),
    "mixdrop": ("Mixdrop", False, 12),
    "uploadhaven.com": ("Uploadhaven", False, 13),
    "krakenfiles.com": ("Krakenfiles", False, 14),
    "itch.io": ("itch.io", False, 15),
    "anonfiles": ("Anonfiles", False, 16),
    "wdho.ru": ("WDHO", False, 17),
    "bowfile.com": ("Bowfile", False, 18),
    "vikingfile.com": ("Vikingfile", False, 19),
    "fileditch": ("Fileditch", False, 20),
    "rootz.so": ("Rootz", False, 21),
    "catbox.moe": ("Catbox", True, 22),
}

_IGNORED_HOSTS = (
    "patreon.com", "discord.gg", "discord.com", "twitter.com", "x.com",
    "instagram.com", "subscribestar.", "ko-fi.com", "boosty.to",
    "steampowered.com", "steamcommunity.com", "youtube.com", "youtu.be",
    "tiktok.com", "reddit.com", "facebook.com", "twitch.tv", "bsky.app",
    "attachments.f95zone.to", "f95zone.to/members", "f95zone.to/threads",
    "f95zone.to/attachments", "dlsite.com", "ci-en.dlsite.com", "fantia.jp",
    "pixiv.net", "vndb.org", "buymeacoffee.com", "gofundme.com",
)

_SKIP_SPOILER_TITLES = ("changelog", "change log", "genre", "tags", "installation", "install", "screenshot", "gallery", "credits", "system requirement", "faq")
_DIRECT_SUPPORTED_HOSTS = ("gofile.io", "pixeldrain.com", "mediafire.com", "buzzheavier.com", "bzzhr.to", "drive.google.com", "drive.usercontent.google.com", "github.com", "archive.org", "huggingface.co", "catbox.moe")


def _host_info(domain: str, label: str = "") -> tuple[str, str, bool, int]:
    dom = str(domain or "").lower().strip()
    if dom.startswith("www."):
        dom = dom[4:]
    lbl_low = str(label or "").lower().strip()
    for key, (name, supported, rank) in _HOST_LABELS.items():
        if key in dom or (lbl_low and key.split(".")[0] in lbl_low):
            return name, dom or key, supported, rank
    clean_lbl = str(label or "").strip()
    if clean_lbl and len(clean_lbl) <= 24:
        return clean_lbl.title() if clean_lbl.isupper() else clean_lbl, dom, False, 50
    return (dom.capitalize() if dom else "Mirror"), dom, False, 50


def _is_direct_host_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").lower()
    if any(k in host for k in _DIRECT_SUPPORTED_HOSTS):
        return True
    if _ARCHIVE_EXT_RE.search(parsed.path or ""):
        return True
    return False


def _is_ignored_url(url: str) -> bool:
    low = str(url or "").lower().strip()
    if not low.startswith(("https://", "http://")):
        return True
    if any(ig in low for ig in _IGNORED_HOSTS):
        return True
    if "f95zone.to/" in low and "/dl/" not in low and "/masked/" not in low:
        return True
    return False


def _is_download_link(url: str, style: str, in_download_section: bool) -> bool:
    low = url.lower()
    if "f95zone.to/dl/" in low or "f95zone.to/masked/" in low:
        return True
    if _is_ignored_url(url):
        return False
    if _ARCHIVE_EXT_RE.search(low):
        return True
    parsed_host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if any(k in parsed_host for k in _HOST_LABELS):
        if "itch.io" in parsed_host and not in_download_section:
            return False
        return True
    if in_download_section and ("has-favicon" in style or "download" in low):
        return True
    return False


def _classify_group(label: str, spoiler_title: str) -> tuple[str, str]:
    combined = f"{spoiler_title} {label}".lower()
    if any(k in combined for k in ("android", "apk", "joiplay")):
        platform = "android"
    elif any(k in combined for k in ("mac", "osx", "macos")):
        platform = "mac"
    elif any(k in combined for k in ("ios", "ipa", "web", "browser", "save file", "saves")):
        platform = "other"
    elif any(k in combined for k in ("win", "linux", "pc", "steam")):
        platform = "pc"
    else:
        platform = "pc"

    if any(k in combined for k in ("compress", "lite", "small", "low-res", "low res")):
        category = "compressed"
    elif any(k in combined for k in ("patch", "hotfix", "fix", "uncensor", "decensor", "translation")):
        category = "patch"
    elif any(k in combined for k in ("mod", "cheat", "gallery", "unlocker")):
        category = "mod"
    elif any(k in combined for k in ("special", "patreon", "deluxe", "bonus", "dlc", "extras", "director", "vip", "subscribestar", "supporter", "fanbox")):
        category = "special"
    elif any(k in combined for k in ("walkthrough", "guide", "pdf")):
        category = "walkthrough"
    elif any(k in combined for k in ("old version", "previous", "archive", "legacy", "save")):
        category = "extra"
    else:
        category = "main"
    return platform, category


class _F95OPParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hidden_depth = 0
        self.in_download_section = False
        self.spoiler_stack: list[dict] = []
        self.awaiting_spoiler_btn = False
        self.current_spoiler_btn_text: list[str] = []
        self.current_link: dict | None = None
        self.line_text_buf: list[str] = []
        self.last_heading = ""
        self.in_bold = 0
        self.bold_buf: list[str] = []
        self.current_label = ""
        self.groups: list[dict] = []
        self._group_map: dict[tuple[str, str], dict] = {}
        self.download_text_chunks: list[str] = []
        self._tag_stack: list[tuple[str, bool]] = []

    def _active_spoiler(self) -> str:
        for sp in reversed(self.spoiler_stack):
            t = sp.get("title", "").strip()
            if t:
                return t
        return ""

    def _ensure_group(self, label: str, spoiler_title: str) -> dict:
        clean_lbl = re.sub(r"\s+", " ", label).strip(" :-–—•|")
        clean_sp = re.sub(r"\s+", " ", spoiler_title).strip(" :-–—•|")
        if clean_sp.lower() in ("spoiler", "click to reveal"):
            clean_sp = ""
        if not clean_lbl:
            clean_lbl = clean_sp or "Download"
        elif clean_sp and clean_sp.lower() not in clean_lbl.lower():
            display_lbl = f"{clean_sp} — {clean_lbl}"
        else:
            display_lbl = clean_lbl
        key = (clean_sp.lower(), clean_lbl.lower())
        if key not in self._group_map:
            platform, category = _classify_group(clean_lbl, clean_sp)
            grp = {
                "id": f"g{len(self.groups)}",
                "label": display_lbl,
                "platform": platform,
                "category": category,
                "note": clean_sp if clean_sp and clean_sp.lower() not in clean_lbl.lower() else "",
                "mirrors": [],
                "_seen_urls": set(),
            }
            self._group_map[key] = grp
            self.groups.append(grp)
        return self._group_map[key]

    def _flush_line_label(self) -> None:
        line = re.sub(r"\s+", " ", "".join(self.line_text_buf)).strip()
        self.line_text_buf.clear()
        if not line:
            return
        if "download" in line.lower() and len(line) <= 48:
            self.in_download_section = True
            return
        # If line looks like a section header (e.g. "Compressed Version" or "Special Edition")
        if self.in_download_section and len(line) <= 64 and not line.startswith("http"):
            # Strip trailing colon
            if line.endswith(":"):
                self.current_label = line[:-1].strip()
            elif any(k in line.lower() for k in ("win", "linux", "mac", "android", "pc", "compress", "special", "patch", "mod", "patreon", "deluxe", "bonus", "dlc", "walkthrough", "full", "extra", "steam", "uncensor", "decensor")):
                self.last_heading = line
        if self.in_download_section:
            self.download_text_chunks.append(line)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}
        cls = ad.get("class", "")
        is_hidden = "u-hidden" in cls.split()
        if is_hidden:
            self.hidden_depth += 1
        if t in ("div", "span", "p", "section", "article", "blockquote", "li", "button"):
            self._tag_stack.append((t, is_hidden))

        if t == "br":
            self._flush_line_label()
            return
        if t in ("div", "p", "li"):
            self._flush_line_label()

        if t == "div" and "bbCodeSpoiler" in cls and "bbCodeSpoiler-content" not in cls:
            self.spoiler_stack.append({"title": "", "depth": len(self._tag_stack)})
            return
        if t == "button" and "bbCodeSpoiler-button" in cls and self.spoiler_stack:
            self.awaiting_spoiler_btn = True
            self.current_spoiler_btn_text.clear()
            return

        if t in ("b", "strong"):
            self.in_bold += 1
            self.bold_buf.clear()

        if t == "a" and self.hidden_depth == 0:
            href = html.unescape(ad.get("href", "").strip())
            style = html.unescape(ad.get("style", ""))
            if href:
                self.current_link = {"href": href, "style": style, "text": []}

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "a" and self.current_link is not None:
            href = self.current_link["href"]
            style = self.current_link["style"]
            lbl = re.sub(r"\s+", " ", "".join(self.current_link["text"])).strip()
            self.current_link = None
            sp_title = self._active_spoiler()
            # Detect download link; skip non-dl links inside changelog/genre spoilers.
            is_dl_link = _is_download_link(href, style, self.in_download_section)
            if is_dl_link and sp_title.lower().strip() in _SKIP_SPOILER_TITLES and "/dl/" not in href.lower() and "/masked/" not in href.lower():
                is_dl_link = False
            if is_dl_link:
                self.in_download_section = True
                # Determine host domain from URL or favicon inline style
                is_f95_dl = ("f95zone.to/dl/" in href.lower()) or ("f95zone.to/masked/" in href.lower())
                host_dom = ""
                if is_f95_dl:
                    mf = _FAVICON_HOST_RE.search(style)
                    if mf:
                        host_dom = mf.group(1).lower()
                else:
                    host_dom = (urllib.parse.urlsplit(href).hostname or "").lower()
                host_name, norm_dom, host_supported, rank = _host_info(host_dom, lbl)
                direct_dl = (not is_f95_dl) and _is_direct_host_url(href)
                # Label preference: current bold/colon prefix before the link, else last heading, else spoiler
                grp_label = self.current_label or self.last_heading or sp_title or "Download"
                grp = self._ensure_group(grp_label, sp_title)
                mirror_label = lbl or host_name.upper()
                dedup_key = (mirror_label.upper(), host_name, is_f95_dl) if mirror_label.upper() in (host_name.upper(), "GDRIVE", "GOOGLE DRIVE", "WORKUPLOAD", "MEGA", "MIXDROP", "DATANODES", "PIXELDRAIN", "GOFILE", "MEDIAFIRE", "BUZZHEAVIER", "UPLOADHAVEN", "VIKINGFILE") else href
                if href not in grp["_seen_urls"] and dedup_key not in grp["_seen_urls"]:
                    grp["_seen_urls"].add(href)
                    grp["_seen_urls"].add(dedup_key)
                    grp["mirrors"].append({
                        "label": mirror_label,
                        "host_name": host_name,
                        "host_domain": norm_dom,
                        "url": href,
                        "is_f95_dl": is_f95_dl,
                        "direct_downloadable": direct_dl,
                        "host_supported": host_supported or direct_dl,
                        "_sort_key": (0 if direct_dl else 1, 0 if host_supported else 1, rank, lbl.lower()),
                    })
            return

        if t in ("b", "strong") and self.in_bold > 0:
            self.in_bold -= 1
            btxt = re.sub(r"\s+", " ", "".join(self.bold_buf)).strip()
            self.bold_buf.clear()
            if btxt and len(btxt) <= 64 and "download" in btxt.lower():
                self.in_download_section = True
                self.current_label = ""
                self.last_heading = ""
            elif btxt and len(btxt) <= 48 and self.in_download_section:
                clean = btxt.rstrip(":").strip()
                if clean and clean.lower() not in ("spoiler", "cheat code", "cheats"):
                    # Keep short descriptive bold headers like "Win/Linux", "Compressed", "Mod"
                    if not clean.lower().startswith("pass"):
                        self.current_label = clean

        if t == "button" and self.awaiting_spoiler_btn:
            self.awaiting_spoiler_btn = False
            stitle = re.sub(r"\s+", " ", "".join(self.current_spoiler_btn_text)).strip()
            if self.spoiler_stack and stitle.lower() not in ("spoiler", ""):
                self.spoiler_stack[-1]["title"] = stitle

        if t in ("div", "p", "li"):
            self._flush_line_label()

        if t in ("div", "span", "p", "section", "article", "blockquote", "li", "button"):
            while self._tag_stack:
                st, was_hidden = self._tag_stack.pop()
                if was_hidden and self.hidden_depth > 0:
                    self.hidden_depth -= 1
                if self.spoiler_stack and len(self._tag_stack) < self.spoiler_stack[-1]["depth"]:
                    self.spoiler_stack.pop()
                    self.current_label = ""
                if st == t:
                    break

    def handle_data(self, data: str) -> None:
        if self.awaiting_spoiler_btn:
            self.current_spoiler_btn_text.append(data)
        if self.current_link is not None:
            self.current_link["text"].append(data)
            return
        if self.hidden_depth > 0:
            return
        if self.in_bold > 0:
            self.bold_buf.append(data)
        self.line_text_buf.append(data)
        # Check for inline "Label:" directly before download links on the same line
        if self.in_download_section and ":" in data:
            txt = "".join(self.line_text_buf)
            before_colon = txt.rsplit(":", 1)[0].strip()
            if before_colon and len(before_colon) <= 48:
                low = before_colon.lower()
                if any(k in low for k in ("win", "linux", "mac", "android", "pc", "compress", "special", "patch", "mod", "apk", "joiplay", "save", "walkthrough", "steam", "uncensor", "decensor", "extra", "bonus", "dlc", "patreon")):
                    self.current_label = before_colon


def _group_sort_key(grp: dict) -> tuple[int, int, str]:
    plat = grp.get("platform", "pc")
    cat = grp.get("category", "main")
    plat_rank = {"pc": 0, "other": 1, "mac": 2, "android": 3}.get(plat, 4)
    cat_rank = {"main": 0, "compressed": 1, "special": 2, "patch": 3, "mod": 4, "extra": 5, "walkthrough": 6}.get(cat, 7)
    return (plat_rank, cat_rank, str(grp.get("label") or "").lower())


def parse_f95_thread_downloads(html_text: str, thread_id: str = "") -> dict:
    """Parse download groups and mirrors from an F95zone thread HTML page."""
    tid = f95zone.parse_thread_id(thread_id)
    thread_url = f"https://f95zone.to/threads/{tid}/" if tid else ""
    if not html_text:
        return {"ok": False, "thread_id": tid, "thread_url": thread_url, "error": "Empty response from F95zone."}

    m_post = _FIRST_POST_RE.search(html_text)
    if not m_post:
        return {"ok": False, "thread_id": tid, "thread_url": thread_url, "error": "Could not locate thread overview post."}
    body = m_post.group(1)

    parser = _F95OPParser()
    parser.feed(body)
    parser._flush_line_label()

    version = ""
    plain_body = re.sub(r"<[^>]+>", "\n", body)
    mv = _VERSION_FIELD_RE.search(plain_body)
    if mv:
        version = html.unescape(mv.group(1)).strip()

    password_hint = ""
    dl_blob = "\n".join(parser.download_text_chunks)
    if dl_blob:
        mp = _PASSWORD_HINT_RE.search(dl_blob)
        if mp:
            cand_pw = mp.group(1).strip(" .,;:()[]")
            if cand_pw.lower() not in ("none", "no", "not", "n/a", "needed", "required", "here"):
                password_hint = cand_pw

    # Sort mirrors and groups, strip internal keys.
    groups: list[dict] = []
    for grp in parser.groups:
        mirrors = grp.get("mirrors") or []
        if not mirrors:
            continue
        mirrors.sort(key=lambda m: m["_sort_key"])
        clean_mirrors = []
        for m in mirrors:
            cm = dict(m)
            cm.pop("_sort_key", None)
            clean_mirrors.append(cm)
        groups.append({
            "id": grp["id"],
            "label": grp["label"],
            "platform": grp["platform"],
            "category": grp["category"],
            "note": grp["note"],
            "mirrors": clean_mirrors,
        })
    groups.sort(key=_group_sort_key)
    for i, grp in enumerate(groups):
        grp["id"] = f"g{i}"

    return {
        "ok": True,
        "thread_id": tid,
        "thread_url": thread_url,
        "version": version,
        "password_hint": password_hint,
        "groups": groups,
    }


def _cache_dir() -> str:
    root = os.environ.get("MIGAKI_CACHE_DIR") or paths.CACHE_DIR
    return os.path.join(root, "f95_downloads")


def _cache_file(tid: str) -> str:
    return os.path.join(_cache_dir(), f"{tid}.json")


def _read_cache(tid: str, *, allow_stale: bool = False) -> dict | None:
    now = time.time()
    with _THREAD_CACHE_LOCK:
        mem = _THREAD_CACHE.get(tid)
        if mem is not None:
            ts, payload = mem
            if allow_stale or (now - ts) < THREAD_CACHE_TTL:
                out = dict(payload)
                out["cached"] = True
                return out
    fp = _cache_file(tid)
    try:
        with open(fp, "r", encoding="utf-8") as f:
            doc = json.load(f)
        if isinstance(doc, dict) and isinstance(doc.get("result"), dict):
            ts = float(doc.get("ts") or 0.0)
            payload = doc["result"]
            if payload.get("ok"):
                with _THREAD_CACHE_LOCK:
                    _THREAD_CACHE[tid] = (ts, payload)
                if allow_stale or (now - ts) < THREAD_CACHE_TTL:
                    out = dict(payload)
                    out["cached"] = True
                    return out
    except (OSError, ValueError, TypeError):
        pass
    return None


def _write_cache(tid: str, result: dict) -> None:
    if not result.get("ok"):
        return
    now = time.time()
    clean = dict(result)
    clean.pop("cached", None)
    clean.pop("stale_warning", None)
    with _THREAD_CACHE_LOCK:
        _THREAD_CACHE[tid] = (now, clean)
    cdir = _cache_dir()
    try:
        os.makedirs(cdir, exist_ok=True)
        tmp = os.path.join(cdir, f".{tid}.tmp.{os.getpid()}.{threading.get_ident()}")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": now, "result": clean}, f, ensure_ascii=False)
        os.replace(tmp, _cache_file(tid))
    except OSError:
        pass


def _pace_thread_request() -> None:
    global _THREAD_LAST_REQ
    if THREAD_MIN_INTERVAL <= 0:
        return
    with _THREAD_PACE_LOCK:
        now = time.monotonic()
        wait = THREAD_MIN_INTERVAL - (now - _THREAD_LAST_REQ)
        if wait > 0:
            time.sleep(wait)
        _THREAD_LAST_REQ = time.monotonic()


def _fallback_stale(tid: str, err_res: dict) -> dict:
    stale = _read_cache(tid, allow_stale=True)
    if stale and stale.get("ok"):
        stale["stale_warning"] = str(err_res.get("error") or "")
        return stale
    return err_res


def _fetch_thread_uncached(tid: str, thread_url: str, cookie: str) -> dict:
    global _CF_COOLDOWN_UNTIL
    now_mono = time.monotonic()
    if now_mono < _CF_COOLDOWN_UNTIL:
        wait_s = max(1, int(_CF_COOLDOWN_UNTIL - now_mono))
        return _fallback_stale(tid, {
            "ok": False,
            "challenge_required": True,
            "cooldown": True,
            "thread_id": tid,
            "thread_url": thread_url,
            "error": f"F95zone requested browser verification recently. Retry in ~{wait_s}s or open the thread in your browser.",
        })

    last_err: dict = {"ok": False, "thread_id": tid, "thread_url": thread_url, "error": "Could not reach F95zone."}
    for attempt in range(2):
        _pace_thread_request()
        try:
            status, hdrs, data, _final_url = base.safe_http_request(
                thread_url,
                headers={
                    "Cookie": cookie,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                    "Referer": "https://f95zone.to/",
                },
                timeout=22.0,
                max_bytes=6 * 1024 * 1024,
                max_redirects=5,
                allowed_statuses=(200, 403, 429, 502, 503, 504),
                provider="f95zone",
            )
        except base.ProviderError as exc:
            last_err = {"ok": False, "thread_id": tid, "thread_url": thread_url, "error": str(exc)}
            if attempt == 0 and any(k in str(exc).lower() for k in ("timed out", "reset", "temporary", "network error")):
                time.sleep(1.5)
                continue
            return _fallback_stale(tid, last_err)

        text = data.decode("utf-8", errors="ignore")
        head_low = text[:8192].lower()
        is_cf_challenge = bool(hdrs.get("cf-mitigated")) or (
            status in (403, 503) and ("<title>just a moment" in head_low or "cf-turnstile" in head_low)
        )
        if is_cf_challenge:
            _CF_COOLDOWN_UNTIL = time.monotonic() + _CF_COOLDOWN_SECONDS
            return _fallback_stale(tid, {
                "ok": False,
                "challenge_required": True,
                "thread_id": tid,
                "thread_url": thread_url,
                "error": "F95zone requested browser verification. Open the thread in your browser.",
            })

        if status in (429, 502, 503, 504):
            last_err = {
                "ok": False,
                "thread_id": tid,
                "thread_url": thread_url,
                "error": f"F95zone temporarily returned HTTP {status}.",
            }
            if attempt == 0:
                ra_raw = str(hdrs.get("retry-after") or "").strip()
                try:
                    wait_s = float(ra_raw) if ra_raw else 2.5
                except ValueError:
                    wait_s = 2.5
                time.sleep(min(max(wait_s, 1.5), 10.0))
                continue
            return _fallback_stale(tid, last_err)

        if 'data-logged-in="false"' in head_low or 'data-logged-in="false"' in text[:32768].lower():
            return {
                "ok": False,
                "needs_cookie": True,
                "thread_id": tid,
                "thread_url": thread_url,
                "error": "F95zone session expired. Update the cookie in Settings.",
            }
        if status != 200:
            return _fallback_stale(tid, {
                "ok": False,
                "thread_id": tid,
                "thread_url": thread_url,
                "error": f"F95zone returned HTTP {status}.",
            })
        parsed = parse_f95_thread_downloads(text, thread_id=tid)
        if parsed.get("ok"):
            _write_cache(tid, parsed)
        return parsed
    return _fallback_stale(tid, last_err)


def fetch_f95_thread_downloads(thread_id_or_url: str, *, force: bool = False) -> dict:
    """Fetch and parse download options from an authenticated F95zone thread page."""
    tid = f95zone.parse_thread_id(thread_id_or_url)
    if not tid:
        return {"ok": False, "error": "Invalid F95zone thread ID or URL."}
    thread_url = f"https://f95zone.to/threads/{tid}/"
    cookie = auth.get_provider_cookie("f95zone")
    if not cookie:
        return {
            "ok": False,
            "needs_cookie": True,
            "thread_id": tid,
            "thread_url": thread_url,
            "error": "F95zone session cookie is not configured. Add it in Settings.",
        }

    if not force:
        cached = _read_cache(tid, allow_stale=False)
        if cached is not None:
            return cached

    # Coalesce concurrent requests for the same thread ID.
    with _INFLIGHT_LOCK:
        evt = _INFLIGHT_EVENTS.get(tid)
        if evt is not None:
            is_owner = False
        else:
            evt = threading.Event()
            _INFLIGHT_EVENTS[tid] = evt
            is_owner = True

    if not is_owner:
        evt.wait(timeout=45.0)
        with _INFLIGHT_LOCK:
            res = _INFLIGHT_RESULTS.get(tid)
        return dict(res) if isinstance(res, dict) else {"ok": False, "thread_id": tid, "thread_url": thread_url, "error": "Timed out waiting for F95zone response."}

    try:
        res = _fetch_thread_uncached(tid, thread_url, cookie)
        with _INFLIGHT_LOCK:
            _INFLIGHT_RESULTS[tid] = res
        return res
    finally:
        with _INFLIGHT_LOCK:
            evt.set()
            _INFLIGHT_EVENTS.pop(tid, None)
            _INFLIGHT_RESULTS.pop(tid, None)
