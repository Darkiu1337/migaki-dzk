"""Cascade CLI bridge, hoster link resolver, and segmented HTTPS downloader.

Reuses the same API-based hoster resolution logic as Cascade (Gofile,
Pixeldrain, MediaFire, Buzzheavier, Google Drive) with strict SSRF validation
and NO CAPTCHA/anti-bot bypassing.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .providers import base

ARCHIVE_EXTENSIONS = (
    ".zip", ".7z", ".rar", ".tar", ".tar.gz", ".tgz",
    ".tar.bz2", ".tbz2", ".tar.xz", ".txz", ".tar.zst",
)
_SEGMENT_THRESHOLD = 4 * 1024 * 1024
_DEFAULT_CONNECTIONS = 8
_CHUNK_BYTES = 256 * 1024

_GOFILE_RE = re.compile(r"gofile\.io/d/([A-Za-z0-9]+)", re.IGNORECASE)
_PIXELDRAIN_FILE_RE = re.compile(r"pixeldrain\.com/(?:u|api/file)/([A-Za-z0-9_-]+)", re.IGNORECASE)
_PIXELDRAIN_LIST_RE = re.compile(r"pixeldrain\.com/l/([A-Za-z0-9_-]+)", re.IGNORECASE)
_MEDIAFIRE_FILE_RE = re.compile(r"mediafire\.com/(?:file|file_premium|download)/([A-Za-z0-9]+)", re.IGNORECASE)
_MEDIAFIRE_FOLDER_RE = re.compile(r"mediafire\.com/folder/([A-Za-z0-9]+)", re.IGNORECASE)
_BUZZHEAVIER_RE = re.compile(r"(?:buzzheavier\.com|bzzhr\.to)/([A-Za-z0-9]+)", re.IGNORECASE)
_GDRIVE_FILE_RE = re.compile(r"drive\.google\.com/file/d/([A-Za-z0-9_-]+)", re.IGNORECASE)
_GDRIVE_ID_RE = re.compile(r"[?&]id=([A-Za-z0-9_-]+)", re.IGNORECASE)
_MF_DIRECT_RE = re.compile(r'href\s*=\s*["\'](https?://download\d*\.mediafire\.com/[^"\']+)["\']', re.IGNORECASE)
_MF_ARIA_RE = re.compile(r'aria-label\s*=\s*["\']Download file["\'][^>]*href\s*=\s*["\'](https?://[^"\']+)["\']', re.IGNORECASE)
_CONTENT_DISP_UTF8_RE = re.compile(r"filename\*\s*=\s*UTF-8''([^;]+)", re.IGNORECASE)
_CONTENT_DISP_RE = re.compile(r'filename\s*=\s*"?([^";\r\n]+)"?', re.IGNORECASE)


def is_archive_filename(name: str) -> bool:
    low = str(name or "").lower().strip()
    return any(low.endswith(ext) for ext in ARCHIVE_EXTENSIONS)


def sanitize_filename(name: str, fallback: str = "download.zip") -> str:
    raw = os.path.basename(urllib.parse.unquote(str(name or "").strip()))
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", raw).strip(" .")
    if not cleaned or cleaned in (".", ".."):
        return fallback
    return cleaned[:180]


def _default_downloads_dir() -> str:
    xdg = os.environ.get("XDG_DOWNLOAD_DIR", "").strip()
    if xdg and os.path.isdir(xdg):
        return xdg
    cfg = os.path.expanduser("~/.config/user-dirs.dirs")
    if os.path.isfile(cfg):
        try:
            with open(cfg, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if line.startswith("XDG_DOWNLOAD_DIR="):
                        val = line.split("=", 1)[1].strip().strip('"')
                        val = val.replace("$HOME", os.path.expanduser("~"))
                        if os.path.isdir(val):
                            return val
        except OSError:
            pass
    return os.path.expanduser("~/Downloads")


def cascade_available() -> bool:
    return shutil.which("cascade") is not None


def parse_cascade_list_json(payload: object, limit: int = 25) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        return []
    out: list[dict] = []
    for it in raw_items:
        if not isinstance(it, dict):
            continue
        name = str(it.get("name") or "").strip()
        save_path = str(it.get("savePath") or "").strip()
        status = str(it.get("status") or "").lower().strip()
        if not is_archive_filename(name) and not is_archive_filename(save_path):
            continue
        if status == "completed" and save_path and not os.path.isfile(save_path):
            continue
        out.append({
            "source": "cascade",
            "id": str(it.get("id") or ""),
            "name": name or os.path.basename(save_path),
            "status": status,
            "savePath": save_path,
            "size": int(it.get("size") or 0),
            "received": int(it.get("received") or 0),
            "speed": float(it.get("speed") or 0.0),
            "url": str(it.get("url") or ""),
        })
    # Prioritize active downloads, then completed newest-appearing items (Cascade lists newest first/last).
    active = [x for x in out if x["status"] in ("downloading", "queued", "paused", "probing", "active")]
    done = [x for x in out if x not in active]
    return (active + done)[:max(1, limit)]


def scan_recent_downloads(downloads_dir: str = "", limit: int = 12) -> list[dict]:
    d = downloads_dir.strip() if downloads_dir else _default_downloads_dir()
    if not d or not os.path.isdir(d):
        return []
    found: list[tuple[float, dict]] = []
    try:
        for fn in os.listdir(d):
            if not is_archive_filename(fn):
                continue
            full = os.path.join(d, fn)
            if not os.path.isfile(full):
                continue
            try:
                st = os.stat(full)
            except OSError:
                continue
            found.append((st.st_mtime, {
                "source": "downloads",
                "id": "",
                "name": fn,
                "status": "completed",
                "savePath": full,
                "size": st.st_size,
                "received": st.st_size,
                "speed": 0.0,
                "url": "",
            }))
    except OSError:
        return []
    found.sort(key=lambda pair: -pair[0])
    return [item for _, item in found[:max(1, limit)]]


def list_cascade_downloads(downloads_dir: str = "", limit: int = 20) -> dict:
    has_cascade = cascade_available()
    cascade_items: list[dict] = []
    if has_cascade:
        try:
            proc = subprocess.run(
                ["cascade", "list", "--json"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                cascade_items = parse_cascade_list_json(json.loads(proc.stdout), limit=limit)
        except (OSError, subprocess.SubprocessError, ValueError):
            cascade_items = []
    seen_paths = {os.path.realpath(it["savePath"]) for it in cascade_items if it.get("savePath")}
    recent = [
        r for r in scan_recent_downloads(downloads_dir, limit=limit)
        if os.path.realpath(r["savePath"]) not in seen_paths
    ]
    merged = (cascade_items + recent)[:limit]
    return {
        "ok": True,
        "available": has_cascade,
        "items": merged,
    }


def _pick_archive_from_list(files: list[dict]) -> dict | None:
    if not files:
        return None
    archives = [f for f in files if is_archive_filename(f.get("filename") or f.get("name") or "")]
    pool = archives if archives else files
    pool.sort(key=lambda f: -int(f.get("size") or 0))
    return pool[0]


def resolve_download_url(url: str) -> dict:
    """Resolve supported hoster pages into a direct HTTPS download URL."""
    raw = str(url or "").strip()
    if not raw:
        return {"ok": False, "error": "URL is empty."}
    low = raw.lower()
    if "f95zone.to/dl/" in low or "f95zone.to/masked/" in low:
        return {
            "ok": False,
            "needs_browser": True,
            "error": "Open this F95zone link in your browser first, then paste the final hoster URL or select the downloaded archive.",
        }
    try:
        parsed = base.validate_https_url(raw, resolve_dns=False)
    except base.ProviderError as exc:
        return {"ok": False, "error": str(exc)}

    host = (parsed.hostname or "").lower()

    # Gofile
    mg = _GOFILE_RE.search(raw)
    if mg:
        cid = mg.group(1)
        try:
            acc = base.safe_http_json(
                "https://api.gofile.io/accounts",
                method="POST",
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                body=b"{}",
                timeout=15.0,
                provider="gofile",
            )
            token = str(((acc or {}).get("data") or {}).get("token") or "") if isinstance(acc, dict) else ""
            if not token:
                return {"ok": False, "error": "Could not obtain Gofile guest token."}
            content = base.safe_http_json(
                f"https://api.gofile.io/contents/{cid}?wt=4fd6sg89d7s6",
                headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
                timeout=15.0,
                provider="gofile",
            )
            data = (content or {}).get("data") if isinstance(content, dict) else None
            if not isinstance(data, dict):
                return {"ok": False, "error": "Gofile returned an unexpected response."}
            children = data.get("children")
            files: list[dict] = []
            if isinstance(children, dict):
                for ch in children.values():
                    if isinstance(ch, dict) and ch.get("type") == "file" and ch.get("link"):
                        files.append({
                            "direct_url": str(ch["link"]),
                            "filename": str(ch.get("name") or "download.zip"),
                            "size": int(ch.get("size") or 0),
                            "headers": {"Cookie": f"accountToken={token}", "Referer": "https://gofile.io/"},
                        })
            elif data.get("type") == "file" and data.get("link"):
                files.append({
                    "direct_url": str(data["link"]),
                    "filename": str(data.get("name") or "download.zip"),
                    "size": int(data.get("size") or 0),
                    "headers": {"Cookie": f"accountToken={token}", "Referer": "https://gofile.io/"},
                })
            picked = _pick_archive_from_list(files)
            if not picked:
                return {"ok": False, "error": "No downloadable files found in Gofile link."}
            picked["ok"] = True
            picked["host"] = "Gofile"
            return picked
        except base.ProviderError as exc:
            return {"ok": False, "error": f"Gofile error: {exc}"}

    # Pixeldrain
    mpf = _PIXELDRAIN_FILE_RE.search(raw)
    if mpf:
        fid = mpf.group(1)
        direct = f"https://pixeldrain.com/api/file/{fid}?download"
        fname = f"{fid}.zip"
        fsize = 0
        try:
            info = base.safe_http_json(
                f"https://pixeldrain.com/api/file/{fid}/info",
                headers={"Accept": "application/json"},
                timeout=12.0,
                provider="pixeldrain",
            )
            if isinstance(info, dict):
                fname = str(info.get("name") or fname)
                fsize = int(info.get("size") or 0)
        except base.ProviderError:
            pass
        return {
            "ok": True,
            "host": "Pixeldrain",
            "direct_url": direct,
            "filename": sanitize_filename(fname),
            "size": fsize,
            "headers": {"Referer": "https://pixeldrain.com/"},
        }
    mpl = _PIXELDRAIN_LIST_RE.search(raw)
    if mpl:
        lid = mpl.group(1)
        try:
            info = base.safe_http_json(
                f"https://pixeldrain.com/api/list/{lid}",
                headers={"Accept": "application/json"},
                timeout=12.0,
                provider="pixeldrain",
            )
            raw_files = (info or {}).get("files") if isinstance(info, dict) else []
            files = [
                {
                    "direct_url": f"https://pixeldrain.com/api/file/{f['id']}?download",
                    "filename": sanitize_filename(str(f.get("name") or f"{f['id']}.zip")),
                    "size": int(f.get("size") or 0),
                    "headers": {"Referer": "https://pixeldrain.com/"},
                }
                for f in (raw_files or [])
                if isinstance(f, dict) and f.get("id")
            ]
            picked = _pick_archive_from_list(files)
            if not picked:
                return {"ok": False, "error": "No files found in Pixeldrain list."}
            picked["ok"] = True
            picked["host"] = "Pixeldrain"
            return picked
        except base.ProviderError as exc:
            return {"ok": False, "error": f"Pixeldrain error: {exc}"}

    # MediaFire folder
    mmff = _MEDIAFIRE_FOLDER_RE.search(raw)
    if mmff:
        fkey = mmff.group(1)
        try:
            api = base.safe_http_json(
                f"https://www.mediafire.com/api/1.5/folder/get_content.php?folder_key={fkey}&content_type=files&response_format=json",
                headers={"Accept": "application/json"},
                timeout=15.0,
                provider="mediafire",
            )
            flist = (((api or {}).get("response") or {}).get("folder_content") or {}).get("files") or []
            cands = [
                {
                    "url": f"https://www.mediafire.com/file/{f['quickkey']}/file",
                    "filename": str(f.get("filename") or "download.zip"),
                    "size": int(f.get("size") or 0),
                }
                for f in flist
                if isinstance(f, dict) and f.get("quickkey")
            ]
            picked = _pick_archive_from_list(cands)
            if not picked:
                return {"ok": False, "error": "No files found in MediaFire folder."}
            return resolve_download_url(picked["url"])
        except base.ProviderError as exc:
            return {"ok": False, "error": f"MediaFire error: {exc}"}

    # MediaFire file page
    if "mediafire.com" in host and not host.startswith("download") and _MEDIAFIRE_FILE_RE.search(raw):
        try:
            status, hdrs, data, _ = base.safe_http_request(
                raw,
                headers={"Accept": "text/html", "Referer": "https://www.mediafire.com/"},
                timeout=15.0,
                max_bytes=2 * 1024 * 1024,
                allowed_statuses=(200, 403, 503),
                provider="mediafire",
            )
            if hdrs.get("cf-mitigated") or status in (403, 503):
                return {
                    "ok": False,
                    "needs_browser": True,
                    "error": "MediaFire requested browser verification. Open the link in your browser.",
                }
            page = data.decode("utf-8", errors="ignore")
            m = _MF_ARIA_RE.search(page) or _MF_DIRECT_RE.search(page)
            if not m:
                return {
                    "ok": False,
                    "needs_browser": True,
                    "error": "Could not extract direct MediaFire link. Download it in your browser.",
                }
            durl = html.unescape(m.group(1)).replace("http://", "https://", 1)
            fname = os.path.basename(urllib.parse.unquote(urllib.parse.urlsplit(durl).path)) or "download.zip"
            return {
                "ok": True,
                "host": "MediaFire",
                "direct_url": durl,
                "filename": sanitize_filename(fname),
                "size": 0,
                "headers": {"Referer": "https://www.mediafire.com/"},
            }
        except base.ProviderError as exc:
            return {"ok": False, "error": f"MediaFire error: {exc}"}

    # Buzzheavier
    mbz = _BUZZHEAVIER_RE.search(raw)
    if mbz:
        base_url = raw.split("?", 1)[0].rstrip("/")
        if not base_url.endswith("/download"):
            dl_probe = base_url + "/download"
        else:
            dl_probe = base_url
        try:
            status, hdrs, _data, _ = base.safe_http_request(
                dl_probe,
                headers={"HX-Request": "true", "Referer": base_url, "Accept": "*/*"},
                timeout=15.0,
                max_bytes=256 * 1024,
                max_redirects=0,
                allowed_statuses=(200, 204, 301, 302, 303, 307, 308, 403, 503),
                provider="buzzheavier",
            )
            redir = hdrs.get("hx-redirect") or hdrs.get("location") or ""
            if redir:
                durl = urllib.parse.urljoin(dl_probe, redir)
                fname = os.path.basename(urllib.parse.unquote(urllib.parse.urlsplit(durl).path)) or "download.zip"
                return {
                    "ok": True,
                    "host": "Buzzheavier",
                    "direct_url": durl,
                    "filename": sanitize_filename(fname),
                    "size": 0,
                    "headers": {"Referer": base_url},
                }
            return {
                "ok": False,
                "needs_browser": True,
                "error": "Buzzheavier did not return a direct link. Download it in your browser.",
            }
        except base.ProviderError as exc:
            return {"ok": False, "error": f"Buzzheavier error: {exc}"}

    # Google Drive
    if "drive.google.com" in host or "drive.usercontent.google.com" in host:
        fid = ""
        mf = _GDRIVE_FILE_RE.search(raw)
        if mf:
            fid = mf.group(1)
        else:
            mi = _GDRIVE_ID_RE.search(raw)
            if mi:
                fid = mi.group(1)
        if fid:
            return {
                "ok": True,
                "host": "Google Drive",
                "direct_url": f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
                "filename": "download.zip",
                "size": 0,
                "headers": {},
            }

    # Direct HTTPS URL fallback
    fname = os.path.basename(urllib.parse.unquote(parsed.path)) or "download.zip"
    return {
        "ok": True,
        "host": host,
        "direct_url": raw,
        "filename": sanitize_filename(fname),
        "size": 0,
        "headers": {},
    }


def _parse_content_disposition(header: str) -> str:
    if not header:
        return ""
    m = _CONTENT_DISP_UTF8_RE.search(header)
    if m:
        return sanitize_filename(urllib.parse.unquote(m.group(1).strip()))
    m = _CONTENT_DISP_RE.search(header)
    if m:
        return sanitize_filename(m.group(1).strip())
    return ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


def _open_ssrf_safe_stream(
    url: str,
    headers: dict[str, str],
    method: str = "GET",
    timeout: float = 30.0,
    max_redirects: int = 8,
    retries: int = 2,
):
    cur_url = url
    cur_headers = {"User-Agent": base.USER_AGENT}
    cur_headers.update(headers)
    initial_origin = None
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            for hop in range(max_redirects + 1):
                parsed = base.validate_https_url(cur_url)
                cur_origin = (parsed.scheme.lower(), (parsed.hostname or "").lower(), parsed.port or 443)
                if hop == 0:
                    initial_origin = cur_origin
                elif cur_origin != initial_origin:
                    for hk in list(cur_headers):
                        if hk.lower() in ("cookie", "authorization", "proxy-authorization"):
                            cur_headers.pop(hk, None)
                req = urllib.request.Request(cur_url, headers=cur_headers, method=method)
                try:
                    resp = _OPENER.open(req, timeout=timeout)
                    return resp, cur_url
                except urllib.error.HTTPError as exc:
                    if exc.code in (301, 302, 303, 307, 308):
                        loc = exc.headers.get("Location") if exc.headers else None
                        exc.close()
                        if not loc:
                            raise base.ProviderError("Redirect missing Location header.") from exc
                        if hop >= max_redirects:
                            raise base.ProviderError("Too many redirects.") from exc
                        cur_url = urllib.parse.urljoin(cur_url, loc)
                        continue
                    if exc.code in (429, 502, 503, 504) and attempt < retries:
                        exc.close()
                        time.sleep(1.0 + attempt * 1.5)
                        raise ConnectionResetError(f"Transient HTTP {exc.code}") from exc
                    raise
            raise base.ProviderError("Too many redirects.")
        except (urllib.error.URLError, TimeoutError, ConnectionResetError, OSError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(1.0 + attempt * 1.5)
                continue
            raise
    if last_exc is not None:
        raise last_exc
    raise base.ProviderError("Download request failed.")


def _probe_url(url: str, headers: dict[str, str]) -> tuple[str, str, int, bool]:
    """Return `(final_url, filename, total_size, accepts_ranges)`."""
    try:
        resp, final_url = _open_ssrf_safe_stream(url, headers, method="HEAD", timeout=15.0)
        with resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            fname = _parse_content_disposition(hdrs.get("content-disposition", ""))
            total = int(hdrs.get("content-length") or 0)
            ranges = "bytes" in hdrs.get("accept-ranges", "").lower()
            return final_url, fname, total, ranges
    except Exception:
        # Some servers reject HEAD; fall back to a 0-0 Range GET probe.
        try:
            probe_hdrs = dict(headers)
            probe_hdrs["Range"] = "bytes=0-0"
            resp, final_url = _open_ssrf_safe_stream(url, probe_hdrs, method="GET", timeout=15.0)
            with resp:
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                fname = _parse_content_disposition(hdrs.get("content-disposition", ""))
                cr = hdrs.get("content-range", "")
                if "/" in cr:
                    tail = cr.rsplit("/", 1)[1].strip()
                    total = int(tail) if tail.isdigit() else 0
                    return final_url, fname, total, True
                total = int(hdrs.get("content-length") or 0)
                ranges = getattr(resp, "status", 200) == 206
                return final_url, fname, total, ranges
        except Exception:
            return url, "", 0, False


def download_file(
    url: str,
    dest_dir: str,
    *,
    filename: str = "",
    headers: dict[str, str] | None = None,
    size_hint: int = 0,
    connections: int = _DEFAULT_CONNECTIONS,
    progress_cb=None,
    cancel_event: threading.Event | None = None,
) -> dict:
    """Download *url* into *dest_dir* using segmented HTTP Range requests when supported."""
    os.makedirs(dest_dir, exist_ok=True)
    req_headers = dict(headers or {})
    final_url, cd_name, probed_size, accepts_ranges = _probe_url(url, req_headers)
    eff_name = sanitize_filename(cd_name or filename or os.path.basename(urllib.parse.urlsplit(final_url).path))
    total = probed_size or int(size_hint or 0)
    final_path = os.path.join(dest_dir, eff_name)
    part_path = final_path + ".migakipart"

    t0 = time.monotonic()
    last_emit = 0.0
    received = 0
    lock = threading.Lock()

    def _emit(force: bool = False) -> None:
        nonlocal last_emit
        if not progress_cb:
            return
        now = time.monotonic()
        if not force and now - last_emit < 0.25:
            return
        last_emit = now
        elapsed = max(0.001, now - t0)
        speed = received / elapsed
        eta = int((total - received) / speed) if total > 0 and speed > 0 else -1
        pct = min(1.0, received / total) if total > 0 else 0.0
        progress_cb({
            "phase": "downloading",
            "filename": eff_name,
            "received": received,
            "total": total,
            "speed": speed,
            "eta": eta,
            "percent": pct,
        })

    use_segmented = accepts_ranges and total >= _SEGMENT_THRESHOLD and connections > 1

    def _run_single_stream() -> None:
        nonlocal received, total
        received = 0
        resp, _ = _open_ssrf_safe_stream(final_url, req_headers, method="GET", timeout=30.0)
        with resp, open(part_path, "wb") as out:
            if total <= 0:
                cl = resp.headers.get("Content-Length") if resp.headers else None
                if cl and str(cl).isdigit():
                    total = int(cl)
            while True:
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Download canceled.")
                chunk = resp.read(_CHUNK_BYTES)
                if not chunk:
                    break
                out.write(chunk)
                received += len(chunk)
                _emit()

    try:
        if use_segmented:
            try:
                n_conn = max(2, min(16, int(connections)))
                # Pre-create sparse file.
                with open(part_path, "wb") as f:
                    f.truncate(total)
                seg_size = (total + n_conn - 1) // n_conn
                ranges = [
                    (i * seg_size, min(total - 1, (i + 1) * seg_size - 1))
                    for i in range(n_conn)
                    if i * seg_size < total
                ]

                def _fetch_seg(rng: tuple[int, int]) -> None:
                    nonlocal received
                    start, end = rng
                    sh = dict(req_headers)
                    sh["Range"] = f"bytes={start}-{end}"
                    resp, _ = _open_ssrf_safe_stream(final_url, sh, method="GET", timeout=30.0)
                    with resp, open(part_path, "r+b") as out:
                        out.seek(start)
                        pos = start
                        while True:
                            if cancel_event and cancel_event.is_set():
                                raise InterruptedError("Download canceled.")
                            chunk = resp.read(_CHUNK_BYTES)
                            if not chunk:
                                break
                            out.write(chunk)
                            pos += len(chunk)
                            with lock:
                                received += len(chunk)
                                _emit()
                        if pos - 1 < end:
                            raise IOError(f"Short read in segment {start}-{end}")

                with ThreadPoolExecutor(max_workers=len(ranges)) as pool:
                    futs = [pool.submit(_fetch_seg, r) for r in ranges]
                    for fut in as_completed(futs):
                        fut.result()
            except InterruptedError:
                raise
            except Exception:
                # Host may reject parallel range connections; fall back to single-stream download.
                if os.path.exists(part_path):
                    try:
                        os.unlink(part_path)
                    except OSError:
                        pass
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Download canceled.")
                _run_single_stream()
        else:
            _run_single_stream()

        _emit(force=True)
        os.replace(part_path, final_path)
        return {"ok": True, "path": final_path, "filename": eff_name, "size": os.path.getsize(final_path)}
    except Exception as exc:
        try:
            if os.path.exists(part_path):
                os.unlink(part_path)
        except OSError:
            pass
        return {"ok": False, "error": str(exc)}


def queue_via_cascade(
    url: str,
    dest_dir: str,
    *,
    progress_cb=None,
    cancel_event: threading.Event | None = None,
) -> dict:
    """Enqueue *url* in Cascade CLI and poll progress until completed."""
    if not cascade_available():
        return {"ok": False, "error": "Cascade CLI is not installed."}
    os.makedirs(dest_dir, exist_ok=True)
    try:
        proc = subprocess.run(
            ["cascade", "add", "--dir", dest_dir, "--json", url],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "error": f"Could not invoke Cascade: {exc}"}
    if proc.returncode != 0:
        return {"ok": False, "error": (proc.stderr or proc.stdout).strip() or "Cascade rejected the download."}
    job_id = ""
    try:
        payload = json.loads(proc.stdout)
        if isinstance(payload, dict):
            job_id = str(payload.get("id") or "")
            if not job_id and isinstance(payload.get("ids"), list) and payload["ids"]:
                job_id = str(payload["ids"][0])
            if not job_id and isinstance(payload.get("items"), list) and payload["items"]:
                job_id = str(payload["items"][0].get("id") or "")
    except ValueError:
        pass
    if not job_id:
        return {"ok": False, "error": "Cascade did not return a download ID."}

    while True:
        if cancel_event and cancel_event.is_set():
            try:
                subprocess.run(["cascade", "pause", job_id], capture_output=True, timeout=5)
            except Exception:
                pass
            return {"ok": False, "error": "Download canceled."}
        try:
            st_proc = subprocess.run(["cascade", "list", "--json"], capture_output=True, text=True, timeout=5)
            data = json.loads(st_proc.stdout) if st_proc.returncode == 0 and st_proc.stdout.strip() else {}
            match = None
            for it in (data.get("items") or []):
                if isinstance(it, dict) and str(it.get("id") or "") == job_id:
                    match = it
                    break
            if match is None:
                return {"ok": False, "error": "Download disappeared from Cascade queue."}
            status = str(match.get("status") or "").lower()
            total = int(match.get("size") or 0)
            recv = int(match.get("received") or 0)
            speed = float(match.get("speed") or 0.0)
            eta = int((total - recv) / speed) if total > 0 and speed > 0 else -1
            pct = min(1.0, recv / total) if total > 0 else 0.0
            if progress_cb:
                progress_cb({
                    "phase": "downloading",
                    "filename": str(match.get("name") or ""),
                    "received": recv,
                    "total": total,
                    "speed": speed,
                    "eta": eta,
                    "percent": pct,
                    "cascade_id": job_id,
                })
            if status == "completed":
                sp = str(match.get("savePath") or "")
                if sp and os.path.isfile(sp):
                    return {"ok": True, "path": sp, "filename": os.path.basename(sp), "size": os.path.getsize(sp)}
                return {"ok": False, "error": "Cascade reported completion but file is missing."}
            if status in ("failed", "error", "canceled"):
                return {"ok": False, "error": f"Cascade download {status}."}
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        time.sleep(0.5)
