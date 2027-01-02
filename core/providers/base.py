"""Base contracts and SSRF-safe HTTP helpers for metadata providers."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import zlib

USER_AGENT = "Migaki/2.5 (Linux desktop catalog; +https://github.com/dzk/migaki-dzk)"
_TAG_STRIP_RE = re.compile(r"<[^>]+>")


class ProviderError(RuntimeError):
    """Raised when a metadata provider request or parse fails."""

    def __init__(
        self,
        message: str,
        *,
        provider: str = "",
        status_code: int = 0,
        retry_after: float | None = None,
    ):
        super().__init__(message)
        self.provider = provider
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class ProviderCapabilities:
    can_search: bool = False
    can_lookup_id: bool = False
    can_lookup_url: bool = False
    can_check_updates: bool = False
    can_browse: bool = False
    can_download: bool = False
    requires_auth: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def strip_html(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", _TAG_STRIP_RE.sub(" ", text)).strip()


def normalize_result(
    *,
    provider: str,
    source_id: str,
    url: str,
    title: str,
    version: str = "",
    dev_status: str = "unknown",
    developer: str = "",
    release_date: str = "",
    updated_date: str = "",
    synopsis: str = "",
    cover_url: str = "",
    tags: list[str] | None = None,
    extra: dict | None = None,
) -> dict:
    ds = dev_status if dev_status in ("unknown", "ongoing", "completed", "on_hold", "abandoned") else "unknown"
    clean_tags = []
    seen = set()
    for t in (tags or []):
        s = str(t or "").strip()
        if not s:
            continue
        low = s.lower()
        if low in seen:
            continue
        seen.add(low)
        clean_tags.append(s[:64])
    return {
        "provider": provider,
        "id": str(source_id or "").strip(),
        "url": str(url or "").strip(),
        "title": str(title or "").strip(),
        "version": str(version or "").strip(),
        "dev_status": ds,
        "developer": str(developer or "").strip(),
        "release_date": str(release_date or "").strip(),
        "updated_date": str(updated_date or "").strip(),
        "synopsis": str(synopsis or "").strip()[:4000],
        "cover_url": str(cover_url or "").strip(),
        "tags": clean_tags[:24],
        "synced_at": utc_now_iso(),
        "extra": extra if isinstance(extra, dict) else {},
    }


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
        ip_obj = ip_obj.ipv4_mapped
    return (not ip_obj.is_global) or ip_obj.is_multicast or ip_obj.is_reserved


def validate_https_url(url: str, *, resolve_dns: bool = True) -> urllib.parse.SplitResult:
    """Validate that *url* is an HTTPS URL pointing to a public global address."""
    raw = str(url or "").strip()
    if not raw or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise ProviderError("Invalid URL.")
    try:
        parsed = urllib.parse.urlsplit(raw)
        port = parsed.port or 443
    except ValueError as exc:
        raise ProviderError(f"Invalid URL: {exc}") from exc
    if parsed.scheme.lower() != "https":
        raise ProviderError("Only https:// URLs are allowed.")
    host = parsed.hostname
    if not host:
        raise ProviderError("URL is missing a hostname.")
    if parsed.username or parsed.password:
        raise ProviderError("URLs with embedded credentials are not allowed.")
    if host.lower() in ("localhost", "localhost.localdomain") or host.lower().endswith(".localhost"):
        raise ProviderError("Localhost URLs are not allowed.")

    # Check literal IPs directly before DNS resolution.
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if _is_forbidden_ip(literal):
            raise ProviderError("Private or loopback addresses are not allowed.")
        return parsed

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ProviderError(f"Could not resolve host '{host}': {exc}") from exc
        if not infos:
            raise ProviderError(f"Could not resolve host '{host}'.")
        for info in infos:
            sockaddr = info[4]
            if not sockaddr:
                continue
            ip_str = sockaddr[0].split("%", 1)[0]
            try:
                ip_obj = ipaddress.ip_address(ip_str)
            except ValueError:
                continue
            if _is_forbidden_ip(ip_obj):
                raise ProviderError("URL resolves to a private or loopback address.")
    return parsed


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def _decompress_bounded(data: bytes, encoding: str, max_bytes: int, provider: str, status: int) -> bytes:
    enc = str(encoding or "").strip().lower()
    if enc not in ("gzip", "x-gzip", "deflate"):
        return data
    wbits = 16 + zlib.MAX_WBITS if "gzip" in enc else zlib.MAX_WBITS
    try:
        dec = zlib.decompressobj(wbits)
        out = dec.decompress(data, max_bytes + 1)
        if len(out) <= max_bytes:
            tail = dec.flush(max_bytes + 1 - len(out))
            out += tail
    except zlib.error:
        # Some servers emit raw deflate without zlib header.
        if enc == "deflate":
            try:
                dec = zlib.decompressobj(-zlib.MAX_WBITS)
                out = dec.decompress(data, max_bytes + 1)
                if len(out) <= max_bytes:
                    out += dec.flush(max_bytes + 1 - len(out))
            except zlib.error as exc:
                raise ProviderError(f"Invalid compressed response: {exc}", provider=provider, status_code=status) from exc
        else:
            raise ProviderError("Invalid gzip response.", provider=provider, status_code=status)
    if len(out) > max_bytes or dec.unconsumed_tail:
        raise ProviderError(
            f"Decompressed response exceeded {max_bytes} bytes.",
            provider=provider,
            status_code=status,
        )
    return out


def safe_http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = 12.0,
    max_bytes: int = 4 * 1024 * 1024,
    max_redirects: int = 3,
    allowed_statuses: tuple[int, ...] = (200,),
    provider: str = "",
) -> tuple[int, dict[str, str], bytes, str]:
    """Perform an HTTPS request with per-hop SSRF validation and bounded read."""
    cur_url = str(url or "").strip()
    cur_headers = {"User-Agent": USER_AGENT}
    if headers:
        cur_headers.update(headers)
    if not any(k.lower() == "accept-encoding" for k in cur_headers):
        cur_headers["Accept-Encoding"] = "gzip, deflate"
    cur_method = method.upper()
    cur_body = body
    initial_origin: tuple[str, str, int] | None = None

    for hop in range(max_redirects + 1):
        parsed = validate_https_url(cur_url)
        cur_origin = (parsed.scheme.lower(), (parsed.hostname or "").lower(), parsed.port or 443)
        if hop == 0:
            initial_origin = cur_origin
        elif cur_origin != initial_origin:
            # Never forward session cookies or auth headers across origins (scheme/host/port).
            for hk in list(cur_headers):
                if hk.lower() in ("cookie", "authorization", "proxy-authorization"):
                    cur_headers.pop(hk, None)

        req = urllib.request.Request(cur_url, data=cur_body, headers=cur_headers, method=cur_method)
        try:
            with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
                status = getattr(resp, "status", resp.getcode())
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                data = resp.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ProviderError(
                        f"Response exceeded {max_bytes} bytes.",
                        provider=provider,
                        status_code=status,
                    )
                data = _decompress_bounded(data, resp_headers.get("content-encoding", ""), max_bytes, provider, status)
                if status not in allowed_statuses:
                    raise ProviderError(
                        f"Unexpected HTTP {status}.",
                        provider=provider,
                        status_code=status,
                    )
                return status, resp_headers, data, cur_url
        except urllib.error.HTTPError as exc:
            try:
                if exc.code in (301, 302, 303, 307, 308):
                    loc = exc.headers.get("Location") if exc.headers else None
                    if not loc:
                        raise ProviderError("Redirect missing Location header.", provider=provider, status_code=exc.code) from exc
                    if hop >= max_redirects:
                        raise ProviderError("Too many redirects.", provider=provider, status_code=exc.code) from exc
                    cur_url = urllib.parse.urljoin(cur_url, loc)
                    if exc.code in (301, 302, 303) and cur_method != "GET":
                        cur_method = "GET"
                        cur_body = None
                        for hk in list(cur_headers):
                            if hk.lower() in ("content-type", "content-length"):
                                cur_headers.pop(hk, None)
                    continue
                status = exc.code
                resp_headers = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else ())}
                try:
                    err_data = exc.read(min(max_bytes, 64 * 1024))
                except OSError:
                    err_data = b""
                if status in allowed_statuses:
                    return status, resp_headers, err_data, cur_url
                retry_after = None
                if status == 429:
                    raw_ra = resp_headers.get("retry-after", "").strip()
                    if raw_ra:
                        try:
                            parsed_ra = float(raw_ra)
                            if parsed_ra > 0:
                                retry_after = parsed_ra
                        except ValueError:
                            retry_after = None
                raise ProviderError(
                    f"HTTP {status}",
                    provider=provider,
                    status_code=status,
                    retry_after=retry_after,
                ) from exc
            finally:
                try:
                    exc.close()
                except OSError:
                    pass
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"Network error: {exc}", provider=provider) from exc

    raise ProviderError("Too many redirects.", provider=provider)


def open_ssrf_safe_stream(
    url: str,
    headers: dict[str, str] | None = None,
    *,
    method: str = "GET",
    timeout: float = 30.0,
    max_redirects: int = 8,
    retries: int = 2,
    provider: str = "",
):
    """Open an HTTPS stream with per-hop SSRF validation, cross-origin credential
    stripping, redirect following, and bounded retries on transient errors."""
    import time
    cur_url = str(url or "").strip()
    cur_headers = {"User-Agent": USER_AGENT}
    if headers:
        cur_headers.update(headers)
    initial_origin: tuple[str, str, int] | None = None
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            for hop in range(max_redirects + 1):
                parsed = validate_https_url(cur_url)
                cur_origin = (parsed.scheme.lower(), (parsed.hostname or "").lower(), parsed.port or 443)
                if hop == 0:
                    initial_origin = cur_origin
                elif cur_origin != initial_origin:
                    for hk in list(cur_headers):
                        if hk.lower() in ("cookie", "authorization", "proxy-authorization"):
                            cur_headers.pop(hk, None)
                req = urllib.request.Request(cur_url, headers=cur_headers, method=method)
                try:
                    resp = _NO_REDIRECT_OPENER.open(req, timeout=timeout)
                    return resp, cur_url
                except urllib.error.HTTPError as exc:
                    if exc.code in (301, 302, 303, 307, 308):
                        loc = exc.headers.get("Location") if exc.headers else None
                        exc.close()
                        if not loc:
                            raise ProviderError("Redirect missing Location header.", provider=provider) from exc
                        if hop >= max_redirects:
                            raise ProviderError("Too many redirects.", provider=provider) from exc
                        cur_url = urllib.parse.urljoin(cur_url, loc)
                        continue
                    if exc.code in (429, 502, 503, 504) and attempt < retries:
                        exc.close()
                        time.sleep(1.0 + attempt * 1.5)
                        raise ConnectionResetError(f"Transient HTTP {exc.code}") from exc
                    raise
            raise ProviderError("Too many redirects.", provider=provider)
        except (urllib.error.URLError, TimeoutError, ConnectionResetError, OSError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(1.0 + attempt * 1.5)
                continue
            raise
    if last_exc is not None:
        raise last_exc
    raise ProviderError("Request failed.", provider=provider)


def safe_http_json(url: str, **kwargs) -> object:
    provider = kwargs.get("provider", "")
    _status, _headers, data, _final_url = safe_http_request(url, **kwargs)
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProviderError("Invalid JSON response.", provider=provider) from exc


class MetadataProvider:
    id: str = ""
    label: str = ""
    capabilities: ProviderCapabilities = ProviderCapabilities()

    def describe(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "capabilities": self.capabilities.to_dict(),
        }

    def match_ref(self, ref: str) -> bool:
        return False

    def search(self, query: str, limit: int = 8) -> list[dict]:
        raise ProviderError(f"{self.label or self.id} does not support search.", provider=self.id)

    def lookup(self, ref: str) -> dict | None:
        raise ProviderError(f"{self.label or self.id} does not support direct lookup.", provider=self.id)

    def check_updates(self, thread_ids: list[str]) -> dict[str, str]:
        raise ProviderError(f"{self.label or self.id} does not support update checks.", provider=self.id)

    def check_source_updates(self, targets: list[tuple[str, dict]]) -> dict[str, dict]:
        """Polymorphic batch/per-source update check returning `{gid: {version, updated_date, ...}}`."""
        raise ProviderError(f"{self.label or self.id} does not support update checks.", provider=self.id)
