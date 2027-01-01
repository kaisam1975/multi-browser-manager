"""精簡的 WebSocket client + Chrome DevTools Protocol 連線（純標準函式庫）。

提供：
  - CDPSession：連到某個分頁，call() 同步呼叫、listeners 接收事件
  - get_session()：每個分頁共用一條連線（縮圖、輸入事件用）
  - screenshot() / dispatch_input() / navigate() / stream_mjpeg()
"""
from __future__ import annotations

import base64
import json
import os
import re
import socket
import struct
import threading
import time
import urllib.parse


# ---------------------------------------------------------------- WebSocket
class WebSocket:
    def __init__(self, url: str, timeout: float = 5.0):
        u = urllib.parse.urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            (
                f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket 握手失敗")
            buf += chunk
        head, rest = buf.split(b"\r\n\r\n", 1)
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status + b" ":
            raise ConnectionError(status.decode(errors="replace"))
        self.buf = bytearray(rest)
        self.sock.settimeout(None)
        self.send_lock = threading.Lock()

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(max(65536, n - len(self.buf)))
            if not chunk:
                raise ConnectionError("WebSocket 已關閉")
            self.buf += chunk
        data = bytes(self.buf[:n])
        del self.buf[:n]
        return data

    @staticmethod
    def _mask(data: bytes, mask: bytes) -> bytes:
        n = len(data)
        if not n:
            return b""
        m = (mask * (n // 4 + 1))[:n]
        return (int.from_bytes(data, "big") ^ int.from_bytes(m, "big")).to_bytes(n, "big")

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        header = bytearray([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        mask = os.urandom(4)
        with self.send_lock:
            self.sock.sendall(bytes(header) + mask + self._mask(payload, mask))

    def send(self, text: str) -> None:
        self._send_frame(0x1, text.encode("utf-8"))

    def recv(self) -> str:
        chunks: list[bytes] = []
        while True:
            b1, b2 = self._read(2)
            fin, opcode = b1 & 0x80, b1 & 0x0F
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else None
            data = self._read(n)
            if mask:
                data = self._mask(data, mask)
            if opcode == 0x8:
                raise ConnectionError("WebSocket 已關閉")
            if opcode == 0x9:
                self._send_frame(0xA, data)
                continue
            if opcode == 0xA:
                continue
            chunks.append(data)
            if fin:
                return b"".join(chunks).decode("utf-8")

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


# ---------------------------------------------------------------- CDP session
class CDPSession:
    def __init__(self, ws_url: str):
        self.ws = WebSocket(ws_url)
        self.next_id = 0
        self.pending: dict[int, list] = {}
        self.lock = threading.Lock()
        self.listeners: list = []
        self.alive = True
        self._viewport: tuple[float, float] | None = None
        self._viewport_at = 0.0
        self.listeners.append(self._auto_dialog)
        threading.Thread(target=self._reader, daemon=True).start()

    def _auto_dialog(self, msg: dict) -> None:
        # 嵌入模式看不到 alert/confirm，自動按確定，避免頁面卡住
        if msg.get("method") == "Page.javascriptDialogOpening":
            self.send("Page.handleJavaScriptDialog", {"accept": True})

    def _reader(self) -> None:
        try:
            while True:
                msg = json.loads(self.ws.recv())
                if "id" in msg:
                    slot = self.pending.pop(msg["id"], None)
                    if slot:
                        slot[1] = msg
                        slot[0].set()
                else:
                    for fn in list(self.listeners):
                        try:
                            fn(msg)
                        except Exception:
                            pass
        except Exception:
            pass
        finally:
            self.alive = False
            for slot in list(self.pending.values()):
                slot[0].set()
            self.pending.clear()
            for fn in list(self.listeners):
                try:
                    fn({"method": "__closed__"})
                except Exception:
                    pass

    def send(self, method: str, params: dict | None = None) -> None:
        """送出但不等回應（事件 callback 裡只能用這個，否則會卡住 reader）。"""
        with self.lock:
            self.next_id += 1
            mid = self.next_id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))

    def call(self, method: str, params: dict | None = None, timeout: float = 5.0) -> dict:
        if not self.alive:
            raise ConnectionError("DevTools 連線已中斷")
        slot: list = [threading.Event(), None]
        with self.lock:
            self.next_id += 1
            mid = self.next_id
            self.pending[mid] = slot
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        if not slot[0].wait(timeout):
            self.pending.pop(mid, None)
            raise TimeoutError(f"{method} 逾時")
        msg = slot[1]
        if msg is None:
            raise ConnectionError("DevTools 連線已中斷")
        if "error" in msg:
            raise RuntimeError(msg["error"].get("message", "CDP error"))
        return msg.get("result", {})

    def metrics(self) -> dict:
        return self.call("Page.getLayoutMetrics")["cssVisualViewport"]

    def viewport(self) -> tuple[float, float]:
        if not self._viewport or time.time() - self._viewport_at > 2:
            vp = self.metrics()
            self._viewport = (vp["clientWidth"], vp["clientHeight"])
            self._viewport_at = time.time()
        return self._viewport

    def close(self) -> None:
        self.alive = False
        self.ws.close()


def ws_url(port: int, tab_id: str) -> str:
    return f"ws://127.0.0.1:{port}/devtools/page/{tab_id}"


SESSIONS: dict[tuple[int, str], CDPSession] = {}
_SESS_LOCK = threading.Lock()


def get_session(port: int, tab_id: str) -> CDPSession:
    key = (port, tab_id)
    with _SESS_LOCK:
        s = SESSIONS.get(key)
        if s and s.alive:
            return s
        s = CDPSession(ws_url(port, tab_id))
        s.send("Page.enable")
        SESSIONS[key] = s
        return s


def drop_sessions(port: int, tab_id: str | None = None) -> None:
    with _SESS_LOCK:
        for key in [k for k in SESSIONS if k[0] == port and (tab_id is None or k[1] == tab_id)]:
            SESSIONS.pop(key).close()


# ---------------------------------------------------------------- 功能
def screenshot(port: int, tab_id: str, width: int = 0, quality: int = 60) -> bytes:
    s = get_session(port, tab_id)
    vp = s.metrics()
    w, h = vp["clientWidth"], vp["clientHeight"]
    scale = min(1.0, width / w) if width and w else 1.0
    r = s.call(
        "Page.captureScreenshot",
        {
            "format": "jpeg",
            "quality": quality,
            # clip 座標是以整份文件為準，所以要加上目前捲動位置
            "clip": {"x": vp["pageX"], "y": vp["pageY"], "width": w, "height": h, "scale": scale},
        },
        timeout=5,
    )
    return base64.b64decode(r["data"])


MOUSE_KEYS = ("modifiers", "button", "buttons", "clickCount", "deltaX", "deltaY")
KEY_KEYS = ("type", "key", "code", "text", "unmodifiedText", "modifiers", "windowsVirtualKeyCode", "commands")


def dispatch_input(port: int, tab_id: str, events: list[dict]) -> None:
    s = get_session(port, tab_id)
    for ev in events:
        kind = ev.get("kind")
        if kind == "mouse":
            w, h = s.viewport()
            p = {"type": ev["type"], "x": float(ev["x"]) * w, "y": float(ev["y"]) * h}
            p.update({k: ev[k] for k in MOUSE_KEYS if k in ev})
            s.call("Input.dispatchMouseEvent", p)
        elif kind == "key":
            s.call("Input.dispatchKeyEvent", {k: ev[k] for k in KEY_KEYS if k in ev})
        elif kind == "text":
            s.call("Input.insertText", {"text": ev.get("text", "")})


_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?!\d)")


def normalize_url(url: str) -> str:
    """沒寫協定的（example.com、localhost:3000）補 https://；data:、about:、chrome: 等保持原樣。"""
    url = url.strip()
    if _SCHEME.match(url):
        return url
    return ("http://" if url.startswith(("localhost", "127.0.0.1")) else "https://") + url


def navigate(port: int, tab_id: str, action: str, url: str = "") -> None:
    s = get_session(port, tab_id)
    if action == "goto":
        s.call("Page.navigate", {"url": normalize_url(url)})
    elif action == "back":
        s.call("Runtime.evaluate", {"expression": "history.back()"})
    elif action == "forward":
        s.call("Runtime.evaluate", {"expression": "history.forward()"})
    elif action == "reload":
        s.call("Page.reload", {})
    else:
        raise ValueError(f"unknown nav action {action}")


def stream_mjpeg(handler, port: int, tab_id: str) -> None:
    """用 Page.startScreencast 把畫面以 MJPEG 串流送給 <img>。每條串流獨立一條 CDP 連線。"""
    s = CDPSession(ws_url(port, tab_id))
    cond = threading.Condition()
    state = {"frame": None, "seq": 0, "closed": False}

    def on_event(msg: dict) -> None:
        m = msg.get("method")
        if m == "Page.screencastFrame":
            p = msg["params"]
            s.send("Page.screencastFrameAck", {"sessionId": p["sessionId"]})
            frame = base64.b64decode(p["data"])
            with cond:
                state["frame"] = frame
                state["seq"] += 1
                cond.notify_all()
        elif m == "__closed__":
            with cond:
                state["closed"] = True
                cond.notify_all()

    s.listeners.append(on_event)
    try:
        s.call("Page.enable")
        s.call(
            "Page.startScreencast",
            {"format": "jpeg", "quality": 75, "maxWidth": 1920, "maxHeight": 1200, "everyNthFrame": 1},
        )
        handler.send_response(200)
        handler.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        handler.wfile.write(b"--frame\r\n")
        last = 0
        while True:
            with cond:
                cond.wait_for(lambda: state["seq"] != last or state["closed"], timeout=2)
                if state["closed"]:
                    break
                frame, last = state["frame"], state["seq"]
            if frame is None:
                continue
            # 畫面沒變時每 2 秒重送一次：讓瀏覽器及時顯示，也能偵測使用者已關掉串流
            handler.wfile.write(
                b"Content-Type: image/jpeg\r\nContent-Length: "
                + str(len(frame)).encode()
                + b"\r\n\r\n"
                + frame
                + b"\r\n--frame\r\n"
            )
            handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass
    finally:
        try:
            s.send("Page.stopScreencast")
        except Exception:
            pass
        s.close()
