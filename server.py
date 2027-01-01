#!/usr/bin/env python3
"""瀏覽器多開管理器（Chrome / Edge / Brave / Vivaldi / Chromium / Firefox） — 純 Python 標準函式庫，無需安裝套件。

每個實例使用獨立 profile（Cookie、登入狀態、擴充功能互不干擾）。
Chromium 系列會開啟 --remote-debugging-port，管理介面透過 DevTools Protocol（cdp.py）
取得即時縮圖／畫面串流並轉送滑鼠鍵盤，所以可用「嵌入模式」在背景執行、畫面直接顯示在 UI 格子裡。

執行：python3 server.py   然後開啟 http://127.0.0.1:18790
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cdp

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
PROFILES_DIR = DATA_DIR / "profiles"
DB_FILE = DATA_DIR / "instances.json"
STATIC_DIR = BASE_DIR / "static"

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "18790"))
DEBUG_PORT_BASE = 9300

LOCK = threading.RLock()
PROCS: dict[str, subprocess.Popen] = {}  # 本次管理器啟動的瀏覽器行程

# 本系統沒有認證，靠「只綁本機 + Host/Origin 白名單」擋外部網站（DNS rebinding / CSRF）。
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
MAX_BODY_BYTES = 1_000_000
# extra_args 不得覆寫管理器自己設定的隔離/除錯參數，也不得關閉瀏覽器安全機制。
BLOCKED_EXTRA_ARGS = {
    "--user-data-dir", "--remote-debugging-port", "--remote-debugging-address",
    "--remote-allow-origins", "--proxy-server", "--disable-web-security",
    "--load-extension", "--disable-extensions-except", "--no-sandbox",
    "--disable-setuid-sandbox", "--allow-file-access-from-files",
    "--allow-insecure-localhost", "--ignore-certificate-errors",
    "-profile", "-p", "--marionette", "-remote-debugging-port",
}
ALLOWED_URL_SCHEMES = {"http", "https", "about", "chrome", "edge", "brave", "vivaldi"}


def validate_extra_args(extra_args: str) -> None:
    for arg in (extra_args or "").split():
        flag = arg.split("=", 1)[0].lower()
        if flag in BLOCKED_EXTRA_ARGS:
            raise BadRequest(f"extra_args 不允許使用 {flag}（會覆寫隔離設定或關閉安全機制）")


def validate_url(url: str, field: str = "url") -> None:
    if not url:
        return
    scheme = urllib.parse.urlparse(url.strip()).scheme.lower()
    if scheme and scheme not in ALLOWED_URL_SCHEMES:
        raise BadRequest(f"{field} 不允許 {scheme}: 協定（只接受 http/https/about/chrome）")


def secure_data_dirs() -> None:
    """data/ 含登入狀態，權限收緊為只有擁有者可讀寫（Windows 上 chmod 效果有限）。"""
    for d in (DATA_DIR, PROFILES_DIR):
        d.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass


# ---------------------------------------------------------------- 瀏覽器偵測
# kind: chromium → 支援 DevTools HTTP 端點（分頁列表/開啟/切換/關閉）
#       firefox  → 獨立 profile 多開、開新分頁；無分頁列表
BROWSERS = {
    "chrome": {
        "label": "Google Chrome", "kind": "chromium", "env": "CHROME_PATH",
        "mac": ["Google Chrome.app/Contents/MacOS/Google Chrome"],
        "win": ["Google/Chrome/Application/chrome.exe"],
        "linux": ["google-chrome", "google-chrome-stable"],
    },
    "edge": {
        "label": "Microsoft Edge", "kind": "chromium", "env": "EDGE_PATH",
        "mac": ["Microsoft Edge.app/Contents/MacOS/Microsoft Edge"],
        "win": ["Microsoft/Edge/Application/msedge.exe"],
        "linux": ["microsoft-edge", "microsoft-edge-stable"],
    },
    "brave": {
        "label": "Brave", "kind": "chromium", "env": "BRAVE_PATH",
        "mac": ["Brave Browser.app/Contents/MacOS/Brave Browser"],
        "win": ["BraveSoftware/Brave-Browser/Application/brave.exe"],
        "linux": ["brave-browser", "brave"],
    },
    "vivaldi": {
        "label": "Vivaldi", "kind": "chromium", "env": "VIVALDI_PATH",
        "mac": ["Vivaldi.app/Contents/MacOS/Vivaldi"],
        "win": ["Vivaldi/Application/vivaldi.exe"],
        "linux": ["vivaldi", "vivaldi-stable"],
    },
    "chromium": {
        "label": "Chromium", "kind": "chromium", "env": "CHROMIUM_PATH",
        "mac": ["Chromium.app/Contents/MacOS/Chromium"],
        "win": ["Chromium/Application/chrome.exe"],
        "linux": ["chromium", "chromium-browser"],
    },
    "firefox": {
        "label": "Firefox", "kind": "firefox", "env": "FIREFOX_PATH",
        "mac": ["Firefox.app/Contents/MacOS/firefox"],
        "win": ["Mozilla Firefox/firefox.exe"],
        "linux": ["firefox", "firefox-esr"],
    },
}


def find_browser(key: str) -> str | None:
    spec = BROWSERS[key]
    env = os.environ.get(spec["env"])
    if env and Path(env).exists():
        return env
    system = platform.system()
    candidates: list[Path] = []
    if system == "Darwin":
        for rel in spec["mac"]:
            candidates += [Path("/Applications") / rel, Path.home() / "Applications" / rel]
    elif system == "Windows":
        for base in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if os.environ.get(base):
                candidates += [Path(os.environ[base]) / rel for rel in spec["win"]]
    else:
        candidates += [Path(p) for p in (shutil.which(n) for n in spec["linux"]) if p]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def available_browsers() -> list[dict]:
    return [
        {"key": k, "label": v["label"], "kind": v["kind"], "path": find_browser(k)}
        for k, v in BROWSERS.items()
    ]


def browser_path(inst: dict) -> str:
    key = inst.get("browser", "chrome")
    path = find_browser(key)
    if not path:
        raise RuntimeError(f"找不到 {BROWSERS[key]['label']}，請安裝或設定環境變數 {BROWSERS[key]['env']}")
    return path


def kind_of(inst: dict) -> str:
    return BROWSERS[inst.get("browser", "chrome")]["kind"]


# ---------------------------------------------------------------- 資料存取
def load_db() -> dict:
    if DB_FILE.exists():
        return json.loads(DB_FILE.read_text("utf-8"))
    return {"instances": []}


def save_db(db: dict) -> None:
    secure_data_dirs()
    tmp = DB_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(db, ensure_ascii=False, indent=2), "utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(DB_FILE)


class InstanceNotFound(Exception):
    """實例 id 不存在。刻意不繼承 KeyError，才能和「請求缺少欄位」區分開。"""


class BadRequest(Exception):
    """請求內容有誤（缺少欄位、JSON 格式錯誤、不支援的值），回傳 400。"""


def require(data: dict, field: str) -> str:
    value = data.get(field)
    if not value:
        raise BadRequest(f"缺少必要欄位：{field}")
    return value


def get_instance(db: dict, iid: str) -> dict:
    for inst in db["instances"]:
        if inst["id"] == iid:
            return inst
    raise InstanceNotFound(iid)


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        return s.connect_ex(("127.0.0.1", port)) == 0


def alloc_port(db: dict) -> int:
    used = {i["debug_port"] for i in db["instances"]}
    port = DEBUG_PORT_BASE
    while port in used or port_in_use(port):
        port += 1
    return port


# ---------------------------------------------------------------- CDP (HTTP 端點)
def cdp_http(port: int, path: str, method: str = "GET", timeout: float = 1.5):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8", "replace")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return body


# ---------------------------------------------------------------- 行程操作（跨平台）
IS_WINDOWS = platform.system() == "Windows"


def popen_detached(args: list[str]) -> subprocess.Popen:
    """啟動與管理器脫鉤的子行程：管理器結束時瀏覽器不會跟著結束。"""
    kw: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if IS_WINDOWS:
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(args, **kw)


def terminate_pid(pid: int) -> bool:
    """請行程正常結束。回傳 False 代表行程已經不存在。"""
    if IS_WINDOWS:
        # Windows 沒有 SIGTERM 語意；不加 /F 的 taskkill 對 headless（無視窗）瀏覽器無效，直接強制結束
        force_kill_pid(pid)
        return True
    try:
        os.kill(pid, signal.SIGTERM)
        return True
    except ProcessLookupError:
        return False


def force_kill_pid(pid: int) -> None:
    """強制結束行程（Windows 連同子行程一起結束）。"""
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=10)
        return
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def firefox_pids(inst: dict) -> list[int]:
    """用 profile 路徑找出這個 Firefox 實例的行程（管理器重啟後也能找回）。"""
    profile = str(PROFILES_DIR / inst["id"])
    try:
        if IS_WINDOWS:
            # 用 PowerShell 查行程的完整命令列（Windows 沒有 pgrep）
            ps = (
                "Get-CimInstance Win32_Process -Filter \"Name='firefox.exe'\" | "
                f"Where-Object {{ $_.CommandLine -like '*{profile}*' }} | "
                "Select-Object -ExpandProperty ProcessId"
            )
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=10
            ).stdout.split()
        elif shutil.which("pgrep"):
            out = subprocess.run(["pgrep", "-f", profile], capture_output=True, text=True, timeout=3).stdout.split()
        else:
            return []
        return [int(x) for x in out if x.isdigit() and int(x) != os.getpid()]
    except Exception:
        return []


def is_running(inst: dict) -> bool:
    p = PROCS.get(inst["id"])
    if p is not None and p.poll() is None:
        return True
    if kind_of(inst) == "firefox":
        return bool(firefox_pids(inst))
    try:
        cdp_http(inst["debug_port"], "/json/version", timeout=0.5)
        return True
    except Exception:
        return False


def list_tabs(inst: dict) -> list[dict]:
    if kind_of(inst) != "chromium":
        return []
    try:
        items = cdp_http(inst["debug_port"], "/json/list")
    except Exception:
        return []
    return [
        {"id": t["id"], "title": t.get("title") or t.get("url"), "url": t.get("url"), "favicon": t.get("faviconUrl")}
        for t in items
        if t.get("type") == "page"
    ]


def resolve_tab(inst: dict, tab_id: str = "") -> str:
    """指定的分頁還在就用它，否則用第一個分頁。"""
    tabs = list_tabs(inst)
    if tab_id and any(t["id"] == tab_id for t in tabs):
        return tab_id
    if not tabs:
        raise RuntimeError("此實例沒有開啟的分頁（或尚未啟動）")
    return tabs[0]["id"]


def pid_on_port(port: int) -> int | None:
    """找出正在監聽該連接埠的行程（用來關閉不是本次管理器啟動的瀏覽器）。"""
    try:
        if IS_WINDOWS:
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=5).stdout
            for line in out.splitlines():
                cols = line.split()
                # 格式：TCP  127.0.0.1:9300  0.0.0.0:0  LISTENING  1234
                if len(cols) >= 5 and cols[3] == "LISTENING" and cols[1].endswith(f":{port}"):
                    return int(cols[4])
            return None
        if not shutil.which("lsof"):
            return None
        out = subprocess.run(
            ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], capture_output=True, text=True, timeout=3
        ).stdout.split()
        return int(out[0]) if out else None
    except Exception:
        return None


# ---------------------------------------------------------------- 實例操作
def firefox_proxy_prefs(proxy: str) -> str:
    """把 proxy 字串轉成 Firefox user.js 設定。"""
    if not proxy:
        return 'user_pref("network.proxy.type", 0);\n'
    u = urllib.parse.urlparse(proxy if "://" in proxy else "http://" + proxy)
    host, port = u.hostname or "", u.port or 8080
    if u.scheme.startswith("socks"):
        return (
            'user_pref("network.proxy.type", 1);\n'
            f'user_pref("network.proxy.socks", "{host}");\nuser_pref("network.proxy.socks_port", {port});\n'
            f'user_pref("network.proxy.socks_version", {4 if u.scheme == "socks4" else 5});\n'
            'user_pref("network.proxy.socks_remote_dns", true);\n'
            'user_pref("network.proxy.http", "");\nuser_pref("network.proxy.ssl", "");\n'
        )
    return (
        'user_pref("network.proxy.type", 1);\n'
        f'user_pref("network.proxy.http", "{host}");\nuser_pref("network.proxy.http_port", {port});\n'
        f'user_pref("network.proxy.ssl", "{host}");\nuser_pref("network.proxy.ssl_port", {port});\n'
        'user_pref("network.proxy.socks", "");\n'
    )


def start_firefox(inst: dict, profile: Path) -> None:
    (profile / "user.js").write_text(
        'user_pref("browser.shell.checkDefaultBrowser", false);\n'
        'user_pref("browser.aboutwelcome.enabled", false);\n'
        'user_pref("datareporting.policy.firstRunURL", "");\n'
        'user_pref("browser.startup.homepage_override.mstone", "ignore");\n'
        + firefox_proxy_prefs(inst.get("proxy", "")),
        "utf-8",
    )
    args = [browser_path(inst), "-profile", str(profile), "-no-remote", "-new-instance"]
    if inst.get("window_size") and "," in inst["window_size"]:
        w, h = inst["window_size"].split(",", 1)
        args += ["-width", w.strip(), "-height", h.strip()]
    if inst.get("headless"):
        args.append("-headless")
    args += [a for a in inst.get("extra_args", "").split() if a]
    args.append(inst.get("start_url") or "about:blank")
    PROCS[inst["id"]] = popen_detached(args)


_UA_CACHE: dict[str, str | None] = {}


def normal_user_agent(inst: dict) -> str | None:
    key = inst.get("browser", "chrome")
    if key in _UA_CACHE:
        return _UA_CACHE[key]
    ua = None
    system = platform.system()
    if system != "Windows":  # Windows 的 chrome.exe --version 不會輸出版本
        try:
            out = subprocess.run([browser_path(inst), "--version"], capture_output=True, text=True, timeout=10).stdout
            m = re.search(r"(\d+)\.\d+\.\d+\.\d+", out)
            if m:
                plat = {
                    "Darwin": "Macintosh; Intel Mac OS X 10_15_7",
                    "Linux": "X11; Linux x86_64",
                }.get(system, "X11; Linux x86_64")
                major = m.group(1)
                ua = f"Mozilla/5.0 ({plat}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"
                if key == "edge":
                    ua += f" Edg/{major}.0.0.0"
        except Exception:
            pass
    _UA_CACHE[key] = ua
    return ua


def start_instance(inst: dict) -> None:
    validate_extra_args(inst.get("extra_args", ""))
    validate_url(inst.get("start_url", ""), "start_url")
    if is_running(inst):
        return
    secure_data_dirs()
    profile = PROFILES_DIR / inst["id"]
    profile.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(profile, 0o700)
    except OSError:
        pass
    if kind_of(inst) == "firefox":
        start_firefox(inst, profile)
        return
    args = [
        browser_path(inst),
        f"--user-data-dir={profile}",
        f"--remote-debugging-port={inst['debug_port']}",
        "--remote-allow-origins=http://127.0.0.1",
        "--no-first-run",
        "--no-default-browser-check",
        "--new-window",
    ]
    if inst.get("proxy"):
        args.append(f"--proxy-server={inst['proxy']}")
    window_size = inst.get("window_size") or ("1280,800" if inst.get("headless") else "")
    if window_size:
        args.append(f"--window-size={window_size}")
    if inst.get("headless"):
        args.append("--headless=new")
        # headless 預設 UA 含 "HeadlessChrome"，很多網站會擋；換成一般 Chrome 的 UA
        ua = normal_user_agent(inst)
        if ua and "--user-agent" not in inst.get("extra_args", ""):
            args.append(f"--user-agent={ua}")
    args += [a for a in inst.get("extra_args", "").split() if a]
    args.append(inst.get("start_url") or "about:blank")

    PROCS[inst["id"]] = popen_detached(args)
    # 等待 debug port 就緒
    for _ in range(40):
        if is_running(inst) and port_in_use(inst["debug_port"]):
            break
        time.sleep(0.1)


def stop_firefox(inst: dict) -> None:
    p = PROCS.pop(inst["id"], None)
    pids = set(firefox_pids(inst))
    if p and p.poll() is None:
        pids.add(p.pid)
    for pid in pids:
        terminate_pid(pid)
    for _ in range(50):
        if not firefox_pids(inst):
            break
        time.sleep(0.1)
    else:
        for pid in firefox_pids(inst):
            force_kill_pid(pid)
    if p:
        try:
            p.wait(timeout=2)
        except Exception:
            pass


def open_url(inst: dict, url: str) -> str | None:
    validate_url(url)
    url = cdp.normalize_url(url)
    if kind_of(inst) == "firefox":
        # 不加 -no-remote：Firefox 會把網址交給正在使用這個 profile 的視窗
        popen_detached([browser_path(inst), "-profile", str(PROFILES_DIR / inst["id"]), "-new-tab", url])
        time.sleep(0.5)
        return None
    t = cdp_http(inst["debug_port"], "/json/new?" + urllib.parse.quote(url, safe=":/?&=#%"), method="PUT")
    return t.get("id") if isinstance(t, dict) else None


def pid_belongs_to_instance(pid: int, inst: dict) -> bool:
    """確認該 pid 真的是這個實例的瀏覽器（命令列含 profile 路徑），避免誤殺占用 port 的別的程式。"""
    if IS_WINDOWS:
        return True  # Windows 無 /proc，維持原行為
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace")
    except OSError:
        return False
    return str(PROFILES_DIR / inst["id"]) in cmdline


def stop_instance(inst: dict) -> None:
    if kind_of(inst) == "firefox":
        return stop_firefox(inst)
    cdp.drop_sessions(inst["debug_port"])
    p = PROCS.pop(inst["id"], None)
    pid = p.pid if p and p.poll() is None else pid_on_port(inst["debug_port"])
    if not pid:
        return
    if not (p and p.poll() is None) and not pid_belongs_to_instance(pid, inst):
        return  # port 被別的程式占用，不是這個實例，不要誤殺
    if not terminate_pid(pid):
        return
    for _ in range(50):
        if not port_in_use(inst["debug_port"]):
            break
        time.sleep(0.1)
    else:
        force_kill_pid(pid)
    if p:
        try:
            p.wait(timeout=2)
        except Exception:
            pass


def serialize(inst: dict) -> dict:
    running = is_running(inst)
    key = inst.get("browser", "chrome")
    return {
        **inst,
        "browser": key,
        "browser_label": BROWSERS[key]["label"],
        "kind": BROWSERS[key]["kind"],
        "running": running,
        "tabs": list_tabs(inst) if running else [],
    }


# ---------------------------------------------------------------- HTTP API
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # 安靜模式
        pass

    def _json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _guard(self) -> bool:
        """Host/Origin 白名單：擋 DNS rebinding 與跨站 CSRF。本機工具（curl 等）不帶 Origin 可通過。"""
        host = (self.headers.get("Host") or "").strip().lower()
        hostname = host[1:].split("]", 1)[0] if host.startswith("[") else host.rsplit(":", 1)[0]
        if hostname not in LOOPBACK_HOSTS and hostname != HOST.lower():
            self._json({"error": "forbidden host"}, 403)
            return False
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin:
            o = urllib.parse.urlparse(origin)
            if o.hostname not in LOOPBACK_HOSTS and o.hostname != HOST.lower():
                self._json({"error": "forbidden origin"}, 403)
                return False
        if (self.headers.get("Sec-Fetch-Site") or "").lower() == "cross-site":
            self._json({"error": "forbidden cross-site request"}, 403)
            return False
        return True

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY_BYTES:
            raise BadRequest("Request body 太大")
        if not n:
            return {}
        try:
            data = json.loads(self.rfile.read(n))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise BadRequest("Request body 不是合法的 JSON") from None
        if not isinstance(data, dict):
            raise BadRequest("Request body 必須是 JSON 物件")
        return data

    def _parts(self):
        return [p for p in urllib.parse.urlparse(self.path).path.split("/") if p]

    # GET
    def do_GET(self):
        if not self._guard():
            return
        parts = self._parts()
        if not parts or parts == ["index.html"]:
            body = (STATIC_DIR / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parts == ["api", "instances"]:
            with LOCK:
                db = load_db()
            return self._json([serialize(i) for i in db["instances"]])
        if parts == ["api", "browsers"]:
            return self._json(available_browsers())
        # 即時縮圖 / 放大後的畫面串流（不持有 LOCK，避免啟動瀏覽器時卡住畫面）
        if len(parts) == 4 and parts[:2] == ["api", "instances"] and parts[3] in ("shot.jpg", "stream"):
            try:
                inst = get_instance(load_db(), parts[2])
                if kind_of(inst) != "chromium":
                    return self._json({"error": "此瀏覽器不支援嵌入畫面"}, 400)
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                tab = resolve_tab(inst, (qs.get("tab") or [""])[0])
                if parts[3] == "stream":
                    if not inst.get("headless"):
                        cdp_http(inst["debug_port"], f"/json/activate/{tab}")  # 有視窗時背景分頁不會繪製
                    return cdp.stream_mjpeg(self, inst["debug_port"], tab)
                img = cdp.screenshot(inst["debug_port"], tab, int((qs.get("w") or ["0"])[0]))
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(img)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(img)
            except InstanceNotFound:
                self._json({"error": "實例不存在"}, 404)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:  # noqa: BLE001
                self._json({"error": str(e)}, 503)
            return
        self._json({"error": "not found"}, 404)

    # POST
    def do_POST(self):
        if not self._guard():
            return
        parts = self._parts()
        try:
            data = self._body()
            # 滑鼠鍵盤輸入與導覽：頻率高，不持有 LOCK
            if len(parts) == 4 and parts[:2] == ["api", "instances"] and parts[3] in ("input", "nav"):
                inst = get_instance(load_db(), parts[2])
                if kind_of(inst) != "chromium":
                    raise BadRequest("此瀏覽器不支援遠端操作")
                if parts[3] == "input":
                    events = data.get("events")
                    if not isinstance(events, list):
                        raise BadRequest("events 必須是陣列")
                else:
                    action = require(data, "action")
                    if action not in ("goto", "back", "forward", "reload"):
                        raise BadRequest(f"不支援的導覽動作：{action}")
                    url = require(data, "url") if action == "goto" else ""
                    validate_url(url)
                tab = resolve_tab(inst, data.get("tab", ""))
                if parts[3] == "input":
                    cdp.dispatch_input(inst["debug_port"], tab, events)
                else:
                    cdp.navigate(inst["debug_port"], tab, action, url)
                return self._json({"ok": True, "tab": tab})
            with LOCK:
                db = load_db()
                # 建立實例
                if parts == ["api", "instances"]:
                    browser = data.get("browser") or "chrome"
                    if browser not in BROWSERS:
                        return self._json({"error": f"不支援的瀏覽器：{browser}"}, 400)
                    validate_extra_args(data.get("extra_args", ""))
                    validate_url(data.get("start_url", ""), "start_url")
                    inst = {
                        "id": uuid.uuid4().hex[:8],
                        "browser": browser,
                        "name": data.get("name") or f"{BROWSERS[browser]['label']} {len(db['instances']) + 1}",
                        "start_url": data.get("start_url", ""),
                        "proxy": data.get("proxy", ""),
                        "window_size": data.get("window_size", ""),
                        "headless": bool(data.get("headless")),
                        "extra_args": data.get("extra_args", ""),
                        "note": data.get("note", ""),
                        "debug_port": alloc_port(db),
                        "created_at": int(time.time()),
                    }
                    db["instances"].append(inst)
                    save_db(db)
                    if data.get("launch"):
                        start_instance(inst)
                    return self._json(serialize(inst), 201)

                if parts[:2] == ["api", "bulk"] and len(parts) == 3:
                    action = parts[2]
                    if action not in ("start", "stop"):
                        raise BadRequest(f"不支援的批次動作：{action}（只接受 start、stop）")
                    for inst in db["instances"]:
                        (start_instance if action == "start" else stop_instance)(inst)
                    return self._json({"ok": True})

                if len(parts) >= 4 and parts[:2] == ["api", "instances"]:
                    inst = get_instance(db, parts[2])
                    action = parts[3]
                    port = inst["debug_port"]
                    if action == "start":
                        start_instance(inst)
                    elif action == "stop":
                        stop_instance(inst)
                    elif action == "restart":
                        stop_instance(inst)
                        start_instance(inst)
                    elif action == "update":
                        if "extra_args" in data:
                            validate_extra_args(data.get("extra_args", ""))
                        if "start_url" in data:
                            validate_url(data.get("start_url", ""), "start_url")
                        for k in ("name", "start_url", "proxy", "window_size", "headless", "extra_args", "note"):
                            if k in data:
                                inst[k] = data[k]
                        save_db(db)
                    elif action == "open":
                        opened = open_url(inst, data.get("url") or "about:blank")
                        return self._json({**serialize(inst), "opened": opened})
                    elif action in ("activate", "close-tab"):
                        if kind_of(inst) != "chromium":
                            raise BadRequest("此瀏覽器不支援分頁管理")
                        tab_id = require(data, "tab_id")
                        if action == "close-tab":
                            cdp.drop_sessions(port, tab_id)
                        cdp_http(port, f"/json/{'activate' if action == 'activate' else 'close'}/{tab_id}")
                    else:
                        raise BadRequest(f"不支援的動作：{action}")
                    return self._json(serialize(inst))
            self._json({"error": "not found"}, 404)
        except InstanceNotFound:
            self._json({"error": "實例不存在"}, 404)
        except BadRequest as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            self._json({"error": str(e) or type(e).__name__}, 500)

    # DELETE
    def do_DELETE(self):
        if not self._guard():
            return
        parts = self._parts()
        if len(parts) == 3 and parts[:2] == ["api", "instances"]:
            with LOCK:
                db = load_db()
                try:
                    inst = get_instance(db, parts[2])
                except InstanceNotFound:
                    return self._json({"error": "實例不存在"}, 404)
                stop_instance(inst)
                db["instances"] = [i for i in db["instances"] if i["id"] != inst["id"]]
                save_db(db)
                if urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("purge") == ["1"]:
                    shutil.rmtree(PROFILES_DIR / inst["id"], ignore_errors=True)
            return self._json({"ok": True})
        self._json({"error": "not found"}, 404)


def main():
    secure_data_dirs()
    if HOST not in LOOPBACK_HOSTS:
        print(f"⚠️ HOST={HOST} 不是本機位址：本系統沒有認證，區網內任何人都能操作你的已登入瀏覽器！", flush=True)
    for b in available_browsers():
        print(f"  {'✓' if b['path'] else '✗'} {b['label']:<16} {b['path'] or '(未安裝)'}")
    print(f"管理介面：http://{HOST}:{PORT}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
