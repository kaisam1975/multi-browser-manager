# API 規格書 — 瀏覽器多開管理器（multi-browser-manager）

> 文件版本：1.2　｜　最後更新：2027-01-01
> 本文件描述 `server.py` 目前實作的對內 HTTP API，前端 `static/index.html` 只透過這些端點運作。需求編號對應 `docs/SRS.md`。

## 1. 基本資訊

| 項目 | 說明 |
|------|------|
| Base URL | `http://127.0.0.1:18790`（可用環境變數 `HOST`、`PORT` 調整） |
| 風格 | RESTful 風格的 JSON API，另有圖片（JPEG）與串流（MJPEG）端點 |
| 認證 | **無**。僅供本機使用，請勿對外開放（見 SRS 第 4 節）。所有端點檢查 `Host`／`Origin` 白名單（`127.0.0.1`／`localhost`／`::1`，或 `HOST` 本身）與 `Sec-Fetch-Site: cross-site`，不符回 403，擋 DNS rebinding 與跨站 CSRF；不帶 `Origin` 的本機工具（curl 等）可通過 |
| Request 格式 | `Content-Type: application/json`（UTF-8）；body 可省略 |
| 回應格式 | JSON（`ensure_ascii=False`，中文不跳脫），圖片與串流端點例外 |
| 版本策略 | 目前沒有版本前綴；破壞性變更時建議改用 `/api/v2/...` |

## 2. 通用錯誤格式

所有 JSON 錯誤回應都是單層物件：

```json
{ "error": "錯誤訊息（中文或瀏覽器回傳的原文）" }
```

| HTTP 狀態碼 | 說明 |
|------------|------|
| 400 | 請求有誤：body 不是合法 JSON 或不是物件、缺少必要欄位（`缺少必要欄位：tab_id`）、不支援的瀏覽器、動作或導覽動作、`events` 不是陣列、對 Firefox 做只有 Chromium 支援的操作 |
| 403 | `Host`／`Origin` 不在白名單，或跨站請求（`Sec-Fetch-Site: cross-site`） |
| 404 | 路徑不存在（`not found`）或實例不存在（`實例不存在`） |
| 500 | 執行時錯誤，例如找不到瀏覽器執行檔、CDP 呼叫失敗、實例沒有分頁 |
| 503 | 縮圖或串流暫時無法取得，例如實例未啟動、沒有分頁、截圖逾時 |


## 3. 端點列表

| 方法 | 路徑 | 說明 | 對應需求 |
|------|------|------|----------|
| GET | `/` | 管理介面 HTML | FR-VIEW-01 |
| GET | `/api/browsers` | 支援的瀏覽器與偵測結果 | FR-BRW-01 |
| GET | `/api/instances` | 實例清單（含即時狀態與分頁） | FR-INST-08 |
| POST | `/api/instances` | 建立實例 | FR-INST-01 |
| POST | `/api/instances/{id}/start` | 啟動 | FR-INST-04 |
| POST | `/api/instances/{id}/stop` | 關閉 | FR-INST-05 |
| POST | `/api/instances/{id}/restart` | 重啟 | FR-INST-06 |
| POST | `/api/instances/{id}/update` | 編輯設定 | FR-INST-02 |
| POST | `/api/instances/{id}/open` | 開新分頁 | FR-VIEW-04 |
| POST | `/api/instances/{id}/activate` | 切到指定分頁（實體視窗） | FR-VIEW-04 |
| POST | `/api/instances/{id}/close-tab` | 關閉分頁 | FR-VIEW-04 |
| POST | `/api/instances/{id}/nav` | 導覽（前往、上一頁、下一頁、重新整理） | FR-VIEW-05 |
| POST | `/api/instances/{id}/input` | 轉送滑鼠、鍵盤、文字輸入 | FR-INPUT-01～03 |
| GET | `/api/instances/{id}/shot.jpg` | 目前畫面截圖 | FR-VIEW-01 |
| GET | `/api/instances/{id}/stream` | 即時畫面 MJPEG 串流 | FR-VIEW-03 |
| POST | `/api/bulk/start`、`/api/bulk/stop` | 全部啟動、全部關閉 | FR-INST-07 |
| DELETE | `/api/instances/{id}` | 刪除實例 | FR-INST-03 |

---

### `GET` `/api/browsers` — 支援的瀏覽器
- **對應需求**：FR-BRW-01
- **成功回應** `200 OK`：`Browser[]`

```json
[
  { "key": "chrome",  "label": "Google Chrome", "kind": "chromium",
    "path": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" },
  { "key": "firefox", "label": "Firefox", "kind": "firefox", "path": null }
]
```

`path` 為 `null` 代表沒有偵測到。

---

### `GET` `/api/instances` — 實例清單
- **對應需求**：FR-INST-08、FR-VIEW-01
- **成功回應** `200 OK`：`InstanceView[]`（見第 4 節）
- **說明**：每次請求都會即時檢查執行狀態，並向各個 Chromium 實例查詢分頁。

---

### `POST` `/api/instances` — 建立實例
- **對應需求**：FR-INST-01
- **Request Body**（全部選填）：

| 名稱 | 型別 | 預設 | 說明 |
|------|------|------|------|
| `browser` | string | `"chrome"` | `chrome` / `edge` / `brave` / `vivaldi` / `chromium` / `firefox` |
| `name` | string | `"<瀏覽器名稱> <序號>"` | 顯示名稱 |
| `start_url` | string | `""` | 起始網址，空白為 `about:blank` |
| `proxy` | string | `""` | 例：`http://127.0.0.1:8080`、`socks5://host:1080` |
| `window_size` | string | `""` | `"寬,高"`；嵌入模式空白時用 `1280,800` |
| `headless` | boolean | `false` | 嵌入模式（API 預設 false，介面預設勾選） |
| `extra_args` | string | `""` | 額外啟動參數，以空白分隔（不支援含空白的參數值）。禁用會覆寫隔離設定或關閉安全機制的旗標：`--user-data-dir`、`--remote-debugging-port`、`--remote-debugging-address`、`--remote-allow-origins`、`--proxy-server`、`--disable-web-security`、`--load-extension`、`--disable-extensions-except`、`--no-sandbox`、`--disable-setuid-sandbox`、`--allow-file-access-from-files`、`--allow-insecure-localhost`、`--ignore-certificate-errors`、`-profile`、`-P`、`--marionette`、`-remote-debugging-port`，違規回 400。`start_url` 與導覽網址只接受 http/https/about/chrome 等協定，`file:` 等回 400。Request body 上限 1 MB |
| `note` | string | `""` | 備註 |
| `launch` | boolean | `false` | 建立後立即啟動 |

```json
{ "browser": "chrome", "name": "帳號 A", "start_url": "https://example.com", "headless": true, "launch": true }
```

- **成功回應** `201 Created`：`InstanceView`
- **可能錯誤**：
  - `400`：不支援的瀏覽器。
  - `500`：`launch: true` 但找不到執行檔。此時實例已經建立，只是沒有啟動。

---

### `POST` `/api/instances/{id}/start` ｜ `/stop` ｜ `/restart`
- **對應需求**：FR-INST-04、FR-INST-05、FR-INST-06
- **Path 參數**：`id`：實例 id
- **Request Body**：不需要
- **成功回應** `200 OK`：`InstanceView`（操作後的狀態）
- **說明**：`start` 對執行中的實例不做任何事；`stop` 對已關閉的實例不做任何事。
- **可能錯誤**：`404`（實例不存在）、`500`（找不到瀏覽器）

---

### `POST` `/api/instances/{id}/update` — 編輯設定
- **對應需求**：FR-INST-02
- **Request Body**：只會套用出現的欄位。可修改 `name`、`start_url`、`proxy`、`window_size`、`headless`、`extra_args`、`note`。

```json
{ "headless": true, "proxy": "" }
```

- **成功回應** `200 OK`：`InstanceView`
- **說明**：不會自動重啟，啟動相關設定要重啟後才生效。

---

### `POST` `/api/instances/{id}/open` — 開新分頁
- **對應需求**：FR-VIEW-04
- **Request Body**：

| 名稱 | 型別 | 必填 | 說明 |
|------|------|------|------|
| `url` | string | 否 | 預設 `about:blank`；會經過網址正規化（FR-VIEW-05） |

- **成功回應** `200 OK`：`InstanceView` 加上 `opened` 欄位

```json
{ "...InstanceView 欄位...": "...", "opened": "5FA5E34371AD54296AB36F5085A456B1" }
```

- **說明**：Chromium 以 `PUT /json/new` 建立分頁，`opened` 為新分頁 id；Firefox 以 `-new-tab` 交給執行中的視窗，`opened` 固定為 `null`。

---

### `POST` `/api/instances/{id}/activate` ｜ `/close-tab`
- **對應需求**：FR-VIEW-04
- **Request Body**：

| 名稱 | 型別 | 必填 | 說明 |
|------|------|------|------|
| `tab_id` | string | 是 | 分頁 id（取自 `InstanceView.tabs[].id`） |

- **成功回應** `200 OK`：`InstanceView`
- **說明**：只適用 Chromium 實例。`activate` 會把實體視窗切到該分頁；`close-tab` 會先關閉該分頁的 CDP 連線，再關閉分頁。
- **可能錯誤**：`400`（缺少 `tab_id`，或實例是 Firefox）、`404`（實例不存在）、`500`（分頁 id 不存在）

---

### `POST` `/api/instances/{id}/nav` — 導覽
- **對應需求**：FR-VIEW-05
- **Request Body**：

| 名稱 | 型別 | 必填 | 說明 |
|------|------|------|------|
| `tab` | string | 否 | 分頁 id；空白或已不存在時改用第一個分頁 |
| `action` | string | 是 | `goto` / `back` / `forward` / `reload` |
| `url` | string | `goto` 時必填 | 會經過網址正規化 |

```json
{ "tab": "7A4F3029AE824B013DAA181054CC9B23", "action": "goto", "url": "example.com" }
```

- **成功回應** `200 OK`：`{ "ok": true, "tab": "<實際使用的分頁 id>" }`
- **可能錯誤**：
  - `400`：缺少 `action`、不支援的導覽動作、`goto` 缺少 `url`、實例是 Firefox。
  - `500`：瀏覽器拒絕該網址（`Cannot navigate to invalid URL`）、實例沒有分頁。

---

### `POST` `/api/instances/{id}/input` — 轉送輸入
- **對應需求**：FR-INPUT-01、FR-INPUT-02、FR-INPUT-03
- **Request Body**：

| 名稱 | 型別 | 必填 | 說明 |
|------|------|------|------|
| `tab` | string | 否 | 同 `nav` |
| `events` | `InputEvent[]` | 是 | 依序執行，任何一個失敗就中止並回傳 500 |

```json
{
  "tab": "7A4F3029AE824B013DAA181054CC9B23",
  "events": [
    { "kind": "mouse", "type": "mousePressed",  "x": 0.05, "y": 0.04, "button": "left", "clickCount": 1 },
    { "kind": "mouse", "type": "mouseReleased", "x": 0.05, "y": 0.04, "button": "left", "clickCount": 1 },
    { "kind": "text",  "text": "你好abc" },
    { "kind": "key",   "type": "rawKeyDown", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8 },
    { "kind": "key",   "type": "keyUp",      "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8 }
  ]
}
```

- **成功回應** `200 OK`：`{ "ok": true, "tab": "<分頁 id>" }`
- **可能錯誤**：`400`（`events` 不是陣列，或實例是 Firefox）、`500`（某個事件執行失敗，後面的事件不會執行）
- **`InputEvent` 定義**：見第 4 節。

---

### `GET` `/api/instances/{id}/shot.jpg` — 截圖
- **對應需求**：FR-VIEW-01
- **Query 參數**：

| 名稱 | 型別 | 必填 | 說明 |
|------|------|------|------|
| `tab` | string | 否 | 分頁 id；預設第一個分頁 |
| `w` | int | 否 | 輸出寬度（px），只會縮小不會放大；`0` 或省略為原尺寸 |

- **成功回應** `200 OK`：`image/jpeg`（品質 60），`Cache-Control: no-store`
- **說明**：只截目前可視範圍（含捲動位置），不是整頁截圖。
- **可能錯誤**：
  - `400`：Firefox 實例。
  - `404`：實例不存在。
  - `503`：未啟動、沒有分頁、截圖逾時（5 秒）。

---

### `GET` `/api/instances/{id}/stream` — 即時畫面串流
- **對應需求**：FR-VIEW-03
- **Query 參數**：`tab`（同上）；前端會另外加 `t=<時間戳>` 避免快取，伺服器會忽略。
- **成功回應** `200 OK`：`Content-Type: multipart/x-mixed-replace; boundary=frame`

```
--frame\r\n
Content-Type: image/jpeg\r\n
Content-Length: <n>\r\n
\r\n
<JPEG bytes>\r\n
--frame\r\n
...
```

- **說明**：
  - 可以直接當 `<img src>` 使用。每條串流會在伺服器端建立一條獨立的 CDP 連線。
  - 畫面沒有變化時每 2 秒重送最後一格。
  - 用戶端中斷連線後，伺服器會在下一次寫入時發現，並停止 screencast。
  - 實體視窗模式會先切到該分頁。
- **可能錯誤**：同 `shot.jpg`（在開始串流前發生時）。

---

### `POST` `/api/bulk/start` ｜ `/api/bulk/stop` — 全部啟動或關閉
- **對應需求**：FR-INST-07
- **成功回應** `200 OK`：`{ "ok": true }`
- **說明**：依序處理所有實例，處理期間會持有全域鎖，時間可能較長。
- **可能錯誤**：`400`（路徑不是 `start` 或 `stop`，此時不會動到任何實例）

---

### `DELETE` `/api/instances/{id}` — 刪除實例
- **對應需求**：FR-INST-03
- **Query 參數**：

| 名稱 | 型別 | 必填 | 說明 |
|------|------|------|------|
| `purge` | `1` / `0` | 否 | `1`：同時刪除 `data/profiles/<id>/`（Cookie、登入狀態），**無法復原** |

- **成功回應** `200 OK`：`{ "ok": true }`
- **可能錯誤**：`404`（實例不存在）

## 4. 資料模型 (Schemas)

### `Instance`（儲存在 `data/instances.json`）

| 欄位 | 型別 | 說明 |
|------|------|------|
| `id` | string | 8 碼十六進位，同時是 profile 資料夾名稱 |
| `browser` | string | 瀏覽器代碼（見 `Browser.key`）；舊資料沒有此欄位時視為 `chrome` |
| `name` | string | 顯示名稱 |
| `start_url` | string | 起始網址 |
| `proxy` | string | Proxy 設定 |
| `window_size` | string | `"寬,高"` |
| `headless` | boolean | 嵌入模式 |
| `extra_args` | string | 額外啟動參數 |
| `note` | string | 備註 |
| `debug_port` | int | CDP 連接埠（Firefox 也會分配，但不使用） |
| `created_at` | int | 建立時間（Unix 秒） |

### `InstanceView`（API 回應）

`Instance` 的所有欄位，再加上：

| 欄位 | 型別 | 說明 |
|------|------|------|
| `browser_label` | string | 瀏覽器顯示名稱 |
| `kind` | string | `chromium` / `firefox` |
| `running` | boolean | 是否執行中 |
| `tabs` | `Tab[]` | 分頁清單（僅限 Chromium 且執行中，否則為空陣列） |

### `Tab`

| 欄位 | 型別 | 說明 |
|------|------|------|
| `id` | string | CDP target id |
| `title` | string | 分頁標題（空白時用網址代替） |
| `url` | string | 目前網址 |
| `favicon` | string \| null | 網站圖示網址 |

### `Browser`

| 欄位 | 型別 | 說明 |
|------|------|------|
| `key` | string | `chrome` / `edge` / `brave` / `vivaldi` / `chromium` / `firefox` |
| `label` | string | 顯示名稱 |
| `kind` | string | `chromium` / `firefox` |
| `path` | string \| null | 偵測到的執行檔路徑 |

### `InputEvent`

依 `kind` 分三種。座標一律是 0–1 的比例，伺服器會乘上頁面可視寬高（快取 2 秒）。

**`kind: "mouse"`**：轉成 CDP `Input.dispatchMouseEvent`

| 欄位 | 型別 | 說明 |
|------|------|------|
| `type` | string | `mousePressed` / `mouseReleased` / `mouseMoved` / `mouseWheel` |
| `x`, `y` | number | 0–1 比例座標 |
| `button` | string | `left` / `middle` / `right` / `none` |
| `buttons` | int | 目前按住的按鍵位元遮罩（拖曳用） |
| `clickCount` | int | 連點次數 |
| `deltaX`, `deltaY` | number | 滾輪位移（px） |
| `modifiers` | int | Alt=1、Ctrl=2、Meta=4、Shift=8 |

**`kind: "key"`**：轉成 CDP `Input.dispatchKeyEvent`，只會傳入下列欄位

| 欄位 | 型別 | 說明 |
|------|------|------|
| `type` | string | `keyDown` / `rawKeyDown` / `keyUp` / `char` |
| `key`, `code` | string | 同 DOM `KeyboardEvent.key`、`code` |
| `windowsVirtualKeyCode` | int | 例：Enter=13、Backspace=8 |
| `text`, `unmodifiedText` | string | 產生的文字（Enter 用 `"\r"`） |
| `modifiers` | int | 同上 |
| `commands` | string[] | 編輯指令，例：`["selectAll"]` |

**`kind: "text"`**：轉成 CDP `Input.insertText`

| 欄位 | 型別 | 說明 |
|------|------|------|
| `text` | string | 直接插入的文字（支援中文等任何 Unicode） |
