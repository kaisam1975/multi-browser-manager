# 程式碼規範 — 瀏覽器多開管理器（multi-browser-manager）

> 文件版本：1.0　｜　最後更新：2027-01-01

## 1. 語言與版本

| 部分 | 語言／版本 | 說明 |
|------|-----------|------|
| 後端 | Python 3.9 以上（開發與測試使用 3.15） | **只使用標準函式庫**，不引入第三方套件 |
| 前端 | HTML + CSS + 原生 JavaScript（ES2020+） | 單一檔案 `static/index.html`，不使用框架、建置工具或外部 CDN |

「零依賴」是本專案的核心原則：使用者下載後直接執行 `python3 server.py` 就要能用。若真的需要第三方套件（例如改用 Playwright），必須先在 SRS 記錄原因，並新增 `requirements.txt`。

## 2. 命名慣例

### Python

| 對象 | 慣例 | 範例 |
|------|------|------|
| 變數 / 函式 | `snake_case` | `debug_port`、`start_instance()` |
| 類別 | `PascalCase` | `CDPSession`、`WebSocket` |
| 模組層級常數 | `UPPER_SNAKE_CASE` | `DEBUG_PORT_BASE`、`BROWSERS` |
| 模組內部用的名稱 | 前綴 `_` | `_SESS_LOCK`、`_UA_CACHE`、`_auto_dialog()` |
| 檔案 | `snake_case.py` | `server.py`、`cdp.py` |

### JavaScript

| 對象 | 慣例 | 範例 |
|------|------|------|
| 變數 / 函式 | `camelCase` | `openZoom()`、`updateThumbs()` |
| 常數表 | `UPPER_SNAKE_CASE` | `SPECIAL`、`CMDS`、`BTN` |
| DOM 快捷 | `$` | `const $ = s => document.querySelector(s)` |

### 其他

| 對象 | 慣例 | 範例 |
|------|------|------|
| API 路徑 | 小寫、連字號分隔、資源用複數 | `/api/instances/{id}/close-tab` |
| JSON 欄位 | `snake_case`（與 Python 一致） | `start_url`、`debug_port`、`browser_label` |
| CSS class | 小寫、連字號分隔 | `.card-head`、`.open-row` |
| CSS 色彩 | 定義為 `:root` 變數，並在暗色模式覆寫 | `--accent`、`--panel` |

## 3. 格式化與 Linting 工具

| 對象 | 工具 | 說明 |
|------|------|------|
| Python 格式化 | Ruff formatter（相容 Black） | 行寬 120 |
| Python Lint | Ruff | |
| JavaScript / HTML | Prettier | 選用，只用在本機、不納入專案依賴 |

這些是開發工具，不是執行依賴，不影響「零依賴」原則。

建議新增 `pyproject.toml`：

```toml
[tool.ruff]
line-length = 120
target-version = "py39"

[tool.ruff.lint]
select = ["E", "F", "W", "I", "B", "UP", "SIM"]
ignore = [
  "E501",    # 長字串（例如 UA、CSS）允許超過行寬
  "BLE001",  # HTTP handler 最外層需要攔截所有例外回傳 JSON
]

[tool.ruff.format]
quote-style = "double"
```

常用指令：

```bash
ruff check .          # 檢查
ruff check . --fix    # 自動修正
ruff format .         # 格式化
python3 -m py_compile server.py cdp.py   # 最低限度的語法檢查（不需安裝任何工具）
```

## 4. 專案結構慣例

```
multi-browser-manager/
├── server.py        # HTTP 伺服器、路由、實例生命週期、瀏覽器偵測與啟動參數
├── cdp.py           # WebSocket client 與 CDP 功能（截圖、串流、輸入、導覽），不依賴 server.py
├── static/
│   └── index.html   # 整個前端（樣式、標記、腳本）
├── data/            # 執行期資料，不進版本控制
│   ├── instances.json
│   └── profiles/<id>/
└── docs/
```

原則：

- **`cdp.py` 只處理「一個連接埠 + 一個分頁」層級的操作**，不認識「實例」，也不讀寫 `instances.json`。與實例有關的邏輯放在 `server.py`。
- 新增瀏覽器：只需在 `server.py` 的 `BROWSERS` 字典加一筆。如果是 Chromium 系列，`kind` 設為 `"chromium"` 就能自動支援所有嵌入功能。
- 新增 API：
  - 高頻率或長時間的請求（輸入、截圖、串流）**不要持有 `LOCK`**。
  - 會修改 `instances.json` 的請求**一定要持有 `LOCK`**。
- 前端維持單一檔案；如果超過約 1000 行，再考慮拆成 `static/app.js`、`static/style.css`，同時要讓 `server.py` 能提供這些靜態檔。

## 5. 註解與文件字串規範

- 說明文字使用**正體中文**；識別字、技術術語、CDP 方法名稱保留英文。
- 模組開頭用 docstring 說明這個模組負責什麼、怎麼執行。
- 公開函式在行為不直覺時才寫 docstring，一行為主：

```python
def resolve_tab(inst: dict, tab_id: str = "") -> str:
    """指定的分頁還在就用它，否則用第一個分頁。"""
```

- 註解用來說明**原因**，不重述程式碼在做什麼。特別是瀏覽器的各種「眉角」，一定要寫清楚：

```python
# clip 座標是以整份文件為準，所以要加上目前捲動位置
# 不加 -no-remote：Firefox 會把網址交給正在使用這個 profile 的視窗
```

- 型別標註：函式參數與回傳值都要標註，並使用 `from __future__ import annotations` 以支援 `str | None` 寫法。

## 6. Commit 訊息規範

採用 [Conventional Commits](https://www.conventionalcommits.org/)，描述可用中文：

```
<type>(<scope>): <描述>
```

| type | 用途 |
|------|------|
| `feat` | 新功能 |
| `fix` | 修 bug |
| `docs` | 只改文件 |
| `refactor` | 不影響行為的重構 |
| `perf` | 效能改善 |
| `chore` | 雜項（設定檔、`.gitignore`） |

scope 建議使用：`server`、`cdp`、`ui`、`firefox`、`docs`。

範例：

```
fix(cdp): data: 與 chrome: 網址不再被補上 https://
feat(ui): 格子大小可用滑桿調整
docs: 新增 SRS 與 API 規格書
```

## 7. 分支策略

小型個人專案，採簡化流程：

- `main`：隨時可執行的版本。
- `feat/<名稱>`、`fix/<名稱>`：開發分支，完成並手動驗證後合併回 `main`。

## 8. 錯誤處理原則

- **HTTP handler 最外層**攔截所有例外，並回傳 `{"error": "<訊息>"}` 與適當狀態碼（見 `docs/API.md` 第 2 節），伺服器不可因為單一請求而中斷。
- **用例外類別區分錯誤種類，不要靠內建例外**：
  - 請求內容有誤時丟 `BadRequest`（對應 400），必填欄位用 `require(data, "欄位")` 檢查。
  - 找不到實例時丟 `InstanceNotFound`（對應 404）。
  - **不要**用 `KeyError` 代表業務錯誤，否則真正的程式錯誤會被誤報成「找不到」。
- **跨平台的行程操作**一律透過 `popen_detached()`、`terminate_pid()`、`force_kill_pid()`、`pid_on_port()`、`firefox_pids()`，不要直接呼叫 `os.kill` 或 `signal.SIGKILL`（Windows 上沒有）。
- 給使用者看的錯誤訊息用中文，並說明怎麼解決。例如：「找不到 Firefox，請安裝或設定環境變數 FIREFOX_PATH」。
- **外部行程與連線**（瀏覽器、CDP、`lsof`、`pgrep`）都可能失敗：
  - 一律設定逾時（HTTP 1.5 秒、CDP 呼叫 5 秒、子行程 3～10 秒）。
  - 「找不到行程」這類可預期的狀況（`ProcessLookupError`）直接忽略，視為已經關閉。
- **CDP 事件 callback 裡不可以呼叫 `CDPSession.call()`**（會卡住 reader thread 造成死結），要改用 `send()`。
- 用戶端中斷連線（`BrokenPipeError`、`ConnectionResetError`）是正常情況，不記錄、不回應。
- 前端的 `localStorage` 讀寫一律包在 try/catch 裡，失敗時使用預設值。API 錯誤以底部提示條顯示，不使用 `alert()`。
- 日誌：伺服器目前關閉了存取日誌（`log_message` 不輸出）。除錯時可以暫時改成 `print`，但不要提交大量日誌輸出。
