#!/usr/bin/env python3
"""deepl_cdp.py — Luna-style DeepL browser hack, native on Linux.
Launches the configured Chromium browser (any Brave/Chromium/Chrome build;
see translate/config.json `brave_bin`) with --remote-debugging-port, drives
deepl.com via CDP: clear input, Input.insertText, poll d-textarea[1] for the
result. Port of LunaTranslator translator/cdp_helper.py + deepl_1.py.
"""
import json
import os
import subprocess
import sys
import threading
import time

import requests
import websocket

# Shared guards/helpers (safe profile check, session purge) live in core.
_REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
from core import process as _proc  # noqa: E402

# A plain desktop UA: headless Brave reports "...HeadlessChrome/..." verbatim,
# which trips DeepL's human check (docs/translate.md).
DESKTOP_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36")
# DeepL's source editor: the host is a custom element, the real focusable /
# contenteditable node is a child (focusing the host alone does not take).
SOURCE_EDITABLE = ('document.getElementsByTagName("d-textarea")[0]'
                   '.querySelector("[contenteditable=true]")')
TARGET = 'document.getElementsByTagName("d-textarea")[1]'


class BraveCDP:
    def __init__(self, config):
        self.config = config
        self.port = config["debugport"]
        self._id = 0
        self.lock = threading.Lock()
        self._ensure_browser()
        self.ws = self._connect()

    def _profile_dir(self):
        raw = self.config["brave_profile"]
        d = os.path.realpath(os.path.abspath(os.path.expanduser(os.path.expandvars(raw))))
        if not _proc.is_safe_automation_profile(d):
            raise RuntimeError(
                f"refusing to use a personal browser profile for automation: {d}"
            )
        os.makedirs(d, exist_ok=True)
        return d

    def _endpoint_is_ours(self):
        return _proc._browser_is_ours(self._profile_dir(), self.port)

    def _port_owned_by_other(self):
        try:
            self._http().get(f"http://127.0.0.1:{self.port}/json/version", timeout=2)
            return True
        except Exception:
            return False

    def _http(self):
        sess = getattr(self, "_session", None)
        if sess is None:
            sess = requests.Session()
            self._session = sess
        return sess

    def _ensure_browser(self):
        try:
            self._http().get(f"http://127.0.0.1:{self.port}/json/list", timeout=3).json()
            if not self._endpoint_is_ours():
                raise RuntimeError(
                    f"port {self.port} belongs to another browser/process; "
                    "refusing to reuse or close its tabs"
                )
            return
        except RuntimeError:
            raise
        except Exception:
            pass
        if self._port_owned_by_other():
            raise RuntimeError(
                f"port {self.port} is already in use by another process; "
                "close it or change debugport before launching DeepL automation"
            )
        # No session restore: drop stale session state so a fresh launch never
        # reopens a pile of DeepL tabs (guarded, isolated profile only).
        profile = self._profile_dir()
        _proc.purge_browser_session(profile)
        cmd = [self.config["brave_bin"], "--no-first-run",
               "--hide-crash-restore-bubble",
               f"--remote-debugging-port={self.port}",
               f"--remote-allow-origins=http://127.0.0.1:{self.port}",
               f"--user-data-dir={profile}"]
        if self.config.get("browser_hidden", True):
            # Hidden from the user, but must not look headless or DeepL shows
            # its clearance widget and refuses to translate.
            cmd += ["--headless=new",
                    "--user-agent=" + self.config.get("user_agent", DESKTOP_UA),
                    "--disable-blink-features=AutomationControlled",
                    "--lang=en-US",
                    # New headless defaults to SwiftShader + background
                    # throttling; use the real GPU (--use-angle=vulkan fails
                    # headless here) and keep timers at full speed.
                    "--enable-gpu",
                    "--ignore-gpu-blocklist",
                    "--disable-background-timer-throttling",
                    "--disable-renderer-backgrounding",
                    "--disable-backgrounding-occluded-windows",
                    "--disable-features=CalculateNativeWinOcclusion"]
        cmd.append(self.config["deepl_url"])
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                self._http().get(f"http://127.0.0.1:{self.port}/json/list", timeout=3).json()
                if not self._endpoint_is_ours():
                    raise RuntimeError(
                        f"port {self.port} is owned by an unexpected process"
                    )
                return
            except RuntimeError:
                raise
            except Exception:
                time.sleep(0.15)
        raise RuntimeError("brave CDP endpoint never came up")

    def _connect(self):
        base = f"http://127.0.0.1:{self.port}"
        infos = self._http().get(f"{base}/json/list", timeout=5).json()
        target = self.config["deepl_url"].split("/en/translator")[0]
        pages = [i for i in infos
                 if i.get("type") == "page" and i.get("webSocketDebuggerUrl")]
        use = next((i for i in pages
                    if (i.get("url") or "").startswith(target)), None)
        if not self._endpoint_is_ours():
            raise RuntimeError(
                f"port {self.port} belongs to another browser/process; refusing to attach"
            )
        if use is not None:
            ws = websocket.create_connection(use["webSocketDebuggerUrl"], timeout=10,
                                             suppress_origin=True)
        elif pages:
            # Reuse an existing tab instead of stacking a new one.
            use = pages[0]
            ws = websocket.create_connection(use["webSocketDebuggerUrl"], timeout=10,
                                             suppress_origin=True)
        else:
            ws = self._new_tab(base)
            use = {"id": None}
        self._close_other_pages(base, use.get("id"), infos=infos)
        self._send(ws, "Page.navigate", {"url": self.config["deepl_url"]})
        self._wait_ready(ws)
        self._wait_editor(ws)
        return ws

    def _reconnect(self):
        """Recover a detached/closed CDP target (Inspector.detached)."""
        try:
            self.ws.close()
        except Exception:
            pass
        self.ws = self._connect()

    def _new_tab(self, base):
        ver = self._http().get(f"{base}/json/version", timeout=5).json()
        bws = websocket.create_connection(ver["webSocketDebuggerUrl"], timeout=10,
                                          suppress_origin=True)
        self._id += 1
        bws.send(json.dumps({"id": self._id, "method": "Target.createTarget",
                             "params": {"url": self.config["deepl_url"]}}))
        res = json.loads(bws.recv())
        bws.close()
        return websocket.create_connection(
            f"ws://127.0.0.1:{self.port}/devtools/page/" + res["result"]["targetId"],
            timeout=10, suppress_origin=True)

    def _close_other_pages(self, base, keep_id, infos=None):
        """Keep exactly one DeepL tab (docs/translate.md). Never raises."""
        try:
            listing = infos if infos is not None else self._http().get(f"{base}/json/list", timeout=3).json()
            extra = [t for t in listing
                     if t.get("type") == "page" and t.get("id")
                     and t.get("id") != keep_id]
            if not extra:
                return
            ver = self._http().get(f"{base}/json/version", timeout=3).json()
            bws = websocket.create_connection(ver["webSocketDebuggerUrl"], timeout=3,
                                              suppress_origin=True)
            for t in extra:
                self._id += 1
                bws.send(json.dumps({"id": self._id, "method": "Target.closeTarget",
                                     "params": {"targetId": t["id"]}}))
                try:
                    bws.recv()
                except Exception:
                    pass
            bws.close()
        except Exception:
            pass

    def _wait_editor(self, ws, timeout=30):
        """Wait until the source editor is in the DOM. DeepL's clearance
        widget can overlay the page and steal focus, but it does not stop us
        from setting the editor content + dispatching input events (see
        _set_source), so focus readiness is deliberately not required."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                r = self._send(ws, "Runtime.evaluate", {
                    "expression": f"!!({SOURCE_EDITABLE})"})
                if r.get("result", {}).get("value"):
                    return
            except Exception:
                pass
            time.sleep(0.3)
        raise RuntimeError("DeepL source editor never appeared")

    def _set_source(self, ws, text):
        """Set the source editor content and fire the input events DeepL
        listens for. Works without focus/user-activation, so the clearance
        widget cannot block it."""
        lit = json.dumps(text)
        expr = ('(() => { const el = %s; if (!el) return false;'
                ' el.focus(); el.textContent = %s;'
                ' for (const t of ["beforeinput", "input"])'
                ' el.dispatchEvent(new InputEvent(t, {bubbles: true,'
                ' inputType: "insertText", data: %s}));'
                ' return true; })()'
                % (SOURCE_EDITABLE, lit, lit))
        r = self._send(ws, "Runtime.evaluate", {"expression": expr})
        return bool(r.get("result", {}).get("value"))

    def _send(self, ws, method, params):
        with self.lock:
            self._id += 1
            ws.send(json.dumps({"id": self._id, "method": method, "params": params}))
            res = json.loads(ws.recv())
        if "result" not in res:
            raise RuntimeError(f"CDP {method} failed: {res}")
        return res["result"]

    def _wait_ready(self, ws, tries=200):
        for _ in range(tries):
            try:
                r = self._send(ws, "Runtime.evaluate", {"expression": "document.readyState"})
                if r.get("result", {}).get("value") == "complete":
                    return
            except Exception:
                pass
            time.sleep(0.2)
        raise RuntimeError("deepl page never reached readyState complete")

    def evaluate(self, expr):
        return self._send(self.ws, "Runtime.evaluate", {"expression": expr})

    def wait_for_result(self, expr, timeout=30):
        for _ in range(int(timeout * 10)):
            state = self.evaluate(expr)
            if state.get("exceptionDetails"):
                raise RuntimeError(f"CDP evaluate exception: {state}")
            value = state.get("result", {}).get("value")
            if value:
                return value
            time.sleep(0.1)
        raise TimeoutError(f"no result for: {expr}")

    def translate(self, content):
        try:
            return self._translate_once(content)
        except Exception:
            self._reconnect()
            return self._translate_once(content)

    def _wait_target_text(self, ws, timeout=30):
        """Wait for DeepL target innerText via MutationObserver (instant wakeup,
        single CDP message instead of 100ms polling loops)."""
        ms = max(1000, int(timeout * 1000))
        expr = (
            "new Promise((resolve, reject) => {"
            f" const read = () => {{"
            f"  const el = {TARGET};"
            "  return (el && el.textContent && el.textContent.trim()) ? (el.innerText || el.textContent) : '';"
            " };"
            " const now = read();"
            " if (now) { resolve(now); return; }"
            " let done = false;"
            " const finish = (v, err) => {"
            "  if (done) return; done = true;"
            "  clearTimeout(timer); obs.disconnect();"
            "  if (err) reject(err); else resolve(v);"
            " };"
            " const obs = new MutationObserver(() => {"
            "  const v = read(); if (v) finish(v, null);"
            " });"
            " obs.observe(document.documentElement, {childList: true, subtree: true, characterData: true});"
            f" const timer = setTimeout(() => finish(null, new Error('timeout')), {ms});"
            "})"
        )
        res = self._send(ws, "Runtime.evaluate", {
            "expression": expr,
            "awaitPromise": True,
            "returnByValue": True,
        })
        if res.get("exceptionDetails"):
            raise TimeoutError(f"CDP wait failed: {res}")
        val = res.get("result", {}).get("value")
        if val:
            return val
        raise TimeoutError(f"no result for: {TARGET}.innerText")

    def _translate_once(self, content):
        ws = self.ws
        self._send(ws, "Runtime.evaluate", {
            "expression": TARGET + '.children[0].innerHTML = ""'})
        if not self._set_source(ws, content):
            raise RuntimeError("DeepL source editor not found")
        return self._wait_target_text(ws, timeout=self.config.get("cdp_timeout", 30))


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    from cfg import load_config
    print(BraveCDP(load_config()).translate(sys.argv[1] if len(sys.argv) > 1 else "おはよう"))
