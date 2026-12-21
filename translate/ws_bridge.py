#!/usr/bin/env python3
"""ws_bridge.py — tiny, dependency-free WebSocket server (RFC 6455).

Only what the translation bridge needs: accept clients, push text frames to
all of them, answer pings, drop the dead. It exists so the CDP Tyrano hook can
serve the SAME ws://127.0.0.1:6677 contract the Textractor fork uses, with no
extra Python dependency (websocket-client is client-only).
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import select
import socket
import stat
import struct
import tempfile
import threading
import time
import urllib.parse

_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_FRAME_BYTES = 1024 * 1024
MAX_CLIENTS = 32
HANDSHAKE_TIMEOUT = 5.0
SEND_TIMEOUT = 5.0


def bridge_token_path() -> str:
    return os.environ.get(
        "MIGAKI_BRIDGE_TOKEN_FILE",
        os.path.expanduser("~/.cache/migaki/bridge.token"),
    )


def _read_secure_token(path: str) -> str:
    """Read a token file only if it is a safe regular file owned by this user;
    tighten permissive permissions to 0600 (symlinks/other owners rejected)."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return ""
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            return ""
        if st.st_mode & 0o077:
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                return ""
        raw = b""
        while len(raw) < 4096:
            chunk = os.read(fd, 512)
            if not chunk:
                break
            raw += chunk
        return raw.decode("utf-8", "replace").strip()
    except OSError:
        return ""
    finally:
        os.close(fd)


def _write_secure_token(path: str, token: str) -> None:
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{os.path.basename(path)}.",
                               suffix=".tmp", dir=parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            fd = -1
            f.write(token)
        os.replace(tmp, path)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


_TOKEN_CACHE = {"path": "", "sig": None, "token": ""}


def get_bridge_token(create: bool = False) -> str:
    env = os.environ.get("MIGAKI_BRIDGE_TOKEN", "")
    if env:
        return env
    path = bridge_token_path()
    try:
        st = os.stat(path)
        sig = (st.st_mtime_ns, st.st_size, st.st_mode)
        if _TOKEN_CACHE["path"] == path and _TOKEN_CACHE["sig"] == sig and _TOKEN_CACHE["token"]:
            return _TOKEN_CACHE["token"]
    except OSError:
        sig = None
    tok = _read_secure_token(path)
    if tok:
        if sig is not None:
            _TOKEN_CACHE.update(path=path, sig=sig, token=tok)
        return tok
    if not create:
        return ""
    tok = secrets.token_hex(24)
    try:
        _write_secure_token(path, tok)
        st = os.stat(path)
        _TOKEN_CACHE.update(path=path, sig=(st.st_mtime_ns, st.st_size, st.st_mode), token=tok)
    except OSError:
        pass
    return tok


def ensure_bridge_token() -> str:
    return get_bridge_token(create=True)


def redact_ws_url(url: str) -> str:
    """URL safe for logs: strips any token query parameter."""
    try:
        parsed = urllib.parse.urlsplit(url)
        if not parsed.query:
            return url
        q = [(k, v) for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
             if k.lower() != "token"]
        return urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(q)))
    except Exception:
        return url.split("?", 1)[0]


def authenticated_ws_url(url: str, token: str | None = None) -> str:
    """Add the local bridge token as a query parameter for loopback URLs."""
    try:
        parsed = urllib.parse.urlsplit(url)
        host = (parsed.hostname or "").lower()
        if host not in ("127.0.0.1", "localhost", "::1"):
            return url
        if "token=" in parsed.query:
            return url
        tok = token if token is not None else get_bridge_token(create=False)
        if not tok:
            return url
        q = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        q.append(("token", tok))
        return urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(q)))
    except Exception:
        return url


def _accept_key(key):
    return base64.b64encode(
        hashlib.sha1((key + _GUID).encode()).digest()).decode()


def _len_bytes(n):
    if n < 126:
        return bytes([n])
    if n < 65536:
        return bytes([126]) + struct.pack(">H", n)
    return bytes([127]) + struct.pack(">Q", n)


class _Client:
    def __init__(self, conn, server):
        self.conn = conn
        self.server = server
        self.alive = True
        self.lock = threading.Lock()

    def send_text(self, text):
        data = text.encode("utf-8")
        frame = bytes([0x81]) + _len_bytes(len(data)) + data
        with self.lock:
            try:
                view = memoryview(frame)
                deadline = time.monotonic() + SEND_TIMEOUT
                while view:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        self.alive = False
                        return
                    _, writable, _ = select.select([], [self.conn], [], remaining)
                    if not writable:
                        self.alive = False
                        return
                    try:
                        sent = self.conn.send(
                            view, getattr(socket, "MSG_DONTWAIT", 0))
                    except BlockingIOError:
                        continue
                    if sent <= 0:
                        self.alive = False
                        return
                    view = view[sent:]
            except OSError:
                self.alive = False

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.conn.recv(n - len(buf))
            if not chunk:
                raise OSError("eof")
            buf += chunk
        return buf

    def reader(self):
        """Consume client frames until close/EOF; answer pings. A text frame is
        an uplink line (the injected RPGMaker hook): the server relays it to the
        other clients (the textbox)."""
        try:
            while True:
                b1, b2 = self._recv_exact(2)
                opcode = b1 & 0x0F
                masked = b2 & 0x80
                ln = b2 & 0x7F
                if ln == 126:
                    ln = struct.unpack(">H", self._recv_exact(2))[0]
                elif ln == 127:
                    ln = struct.unpack(">Q", self._recv_exact(8))[0]
                if ln > MAX_FRAME_BYTES:
                    raise ValueError("frame exceeds size limit")
                mask = self._recv_exact(4) if masked else b""
                payload = self._recv_exact(ln) if ln else b""
                if masked and payload:
                    n = len(payload)
                    mask_full = (mask * ((n + 3) // 4))[:n]
                    payload = (
                        int.from_bytes(payload, "big") ^ int.from_bytes(mask_full, "big")
                    ).to_bytes(n, "big")
                if opcode == 0x8:  # close
                    break
                if opcode == 0x9:  # ping -> pong (echo, capped)
                    payload = payload[:125]
                    with self.lock:
                        self.conn.sendall(bytes([0x8A]) + _len_bytes(len(payload)) + payload)
                elif opcode == 0x1:  # text: uplink line
                    try:
                        self.server._on_client_text(self, payload.decode("utf-8", "replace"))
                    except Exception:
                        pass
        except (OSError, ValueError, TimeoutError):
            pass
        self.alive = False
        try:
            self.conn.close()
        except OSError:
            pass


class WSBridgeServer:
    """Broadcast/relay server on host:port. start() is non-blocking. Text frames
    received from a client are relayed to the other clients when relay=True
    (the injected RPGMaker hook sends its tagged lines this way)."""

    def __init__(self, host="127.0.0.1", port=6677, relay=True, on_text=None,
                 token=None, allow_unauthenticated=False):
        self.host, self.port = host, port
        self.relay = relay
        self.on_text = on_text
        self._explicit_token = token is not None
        self.token = token if token is not None else ("" if allow_unauthenticated else ensure_bridge_token())
        self.allow_unauthenticated = bool(allow_unauthenticated)
        self.clients = set()
        self._pending = 0
        self.lock = threading.Lock()
        self._sock = None

    def start(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((self.host, self.port))
        self.port = s.getsockname()[1]
        s.listen(16)
        self._sock = s
        threading.Thread(target=self._accept_loop, daemon=True).start()
        return self

    def _accept_loop(self):
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with self.lock:
                if len(self.clients) + self._pending >= MAX_CLIENTS:
                    try:
                        conn.close()
                    except OSError:
                        pass
                    continue
                self._pending += 1
            threading.Thread(target=self._handshake_entry, args=(conn,),
                             daemon=True).start()

    def _handshake_entry(self, conn):
        try:
            c = self._handshake(conn)
        except Exception:
            c = None
            try:
                conn.close()
            except OSError:
                pass
        # Decrement pending and register the client atomically so another
        # handshake can never slip past MAX_CLIENTS in between.
        with self.lock:
            self._pending = max(0, self._pending - 1)
            if c is not None:
                self.clients.add(c)
        if c is None:
            return
        c.reader()
        with self.lock:
            self.clients.discard(c)

    def _origin_allowed(self, origin: str) -> bool:
        if not origin:
            return True  # non-browser local clients (Python/Textractor)
        o = origin.strip().lower()
        if o in ("file://", "file:///", "null", "app://"):
            return True
        try:
            parsed = urllib.parse.urlsplit(o)
        except ValueError:
            return False
        if parsed.scheme == "chrome-extension":
            return (not parsed.username and not parsed.password
                    and not parsed.query and not parsed.fragment
                    and parsed.port is None
                    and parsed.path in ("", "/")
                    and bool(re.fullmatch(r"[a-p]{32}", parsed.hostname or "")))
        if parsed.scheme not in ("http", "https", "ws", "wss"):
            return False
        if parsed.username or parsed.password or parsed.path not in ("", "/"):
            return False
        try:
            port = parsed.port
        except ValueError:
            return False
        return ((parsed.hostname or "") in ("127.0.0.1", "localhost", "::1")
                and port == self.port)

    def _handshake(self, conn):
        try:
            deadline = time.monotonic() + HANDSHAKE_TIMEOUT
            req = b""
            while b"\r\n\r\n" not in req and len(req) < 65536:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    conn.close()
                    return None
                conn.settimeout(remaining)
                chunk = conn.recv(4096)
                if not chunk:
                    conn.close()
                    return
                req += chunk
            if b"\r\n\r\n" not in req:
                conn.close()
                return None
            lines = req.decode("latin-1").split("\r\n")
            request_line = lines[0] if lines else ""
            try:
                method, target, _ver = request_line.split(" ", 2)
            except ValueError:
                conn.close()
                return None
            if method != "GET":
                conn.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
                conn.close()
                return None
            parsed = urllib.parse.urlsplit(target)
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            key = headers.get("sec-websocket-key")
            if not key:
                conn.close()
                return None
            if not self._origin_allowed(headers.get("origin", "")):
                conn.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
                conn.close()
                return None
            supplied = urllib.parse.parse_qs(parsed.query).get("token", [""])[0]
            header_tok = headers.get("x-migaki-token", "")
            supplied = supplied or header_tok
            if not self.allow_unauthenticated:
                if not self.token or not hmac.compare_digest(supplied, self.token):
                    conn.sendall(b"HTTP/1.1 401 Unauthorized\r\n\r\n")
                    conn.close()
                    return None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                conn.close()
                return None
            conn.settimeout(remaining)
            resp = ("HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    "Sec-WebSocket-Accept: " + _accept_key(key) + "\r\n\r\n")
            conn.sendall(resp.encode())
            conn.settimeout(None)
        except (OSError, TimeoutError):
            try:
                conn.close()
            except OSError:
                pass
            return None
        return _Client(conn, self)

    def _on_client_text(self, sender, text):
        """A client (the injected page hook) sent a line: relay it to the rest."""
        if self.on_text is not None:
            try:
                self.on_text(text)
            except Exception:
                pass
        if self.relay and text:
            self.broadcast(text, exclude=sender)

    def broadcast(self, text, exclude=None):
        with self.lock:
            clients = [c for c in self.clients if c is not exclude]
        dead = []
        for c in clients:
            if c.alive:
                c.send_text(text)
            if not c.alive:
                dead.append(c)
        if dead:
            with self.lock:
                for c in dead:
                    self.clients.discard(c)

    def count(self):
        with self.lock:
            return len(self.clients)
