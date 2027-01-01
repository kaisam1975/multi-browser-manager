# 軟體需求規範書 (SRS) — 瀏覽器多開管理器（multi-browser-manager）

> 文件版本：1.1　｜　最後更新：2027-01-01
> 本文件依據現有程式碼（`server.py`、`cdp.py`、`static/index.html`）整理，描述的是**目前已實作**的行為；標示「待確認」者為尚未決定的事項。

## 1. 簡介

### 1.1 目的

說明「瀏覽器多開管理器」的功能範圍、行為與限制，供開發者維護、擴充功能時參考，也作為 `docs/API.md` 的需求來源。

### 1.2 專案範圍

本系統是一個**在本機執行**的網頁管理介面，用來：

- 啟動多個彼此獨立（各自 profile）的瀏覽器實例，支援 Chrome、Edge、Brave、Vivaldi、Chromium、Firefox。
- 在同一個網頁以「格子牆」顯示每個 Chromium 系列實例的即時縮圖，點擊後放大成即時畫面，並可直接用滑鼠、鍵盤操作。
- 集中管理實例的建立、編輯、刪除、啟動、關閉、重啟，以及分頁的開啟、切換、關閉。

**不在範圍內**：

- 遠端（跨機器）管理、多使用者、帳號登入與權限控管。
- 自動化腳本（Playwright / Selenium 流程）、排程、批次操作同一網址。
- 指紋偽裝（除了嵌入模式的 User-Agent 修正以外）。
- 音訊串流、檔案上傳對話框、從遠端頁面複製到本機剪貼簿。

### 1.3 名詞定義

| 詞彙 | 說明 |
|------|------|
| 實例 (Instance) | 一個受管理的瀏覽器設定＋其專屬 profile 資料夾；啟動後對應一個瀏覽器行程 |
| Profile | 瀏覽器的使用者資料夾（Cookie、登入狀態、擴充功能、歷史紀錄），位於 `data/profiles/<實例 id>/` |
| Chromium 系列 | Chrome / Edge / Brave / Vivaldi / Chromium，程式內 `kind = "chromium"` |
| CDP | Chrome DevTools Protocol，Chromium 透過 `--remote-debugging-port` 提供的控制介面 |
| Debug port | 每個 Chromium 實例專屬的 CDP 連接埠，從 9300 起自動分配 |
| 嵌入模式 | 以 `--headless=new` 啟動，不開實體視窗，畫面只出現在管理介面；資料欄位為 `headless` |
| 實體視窗模式 | 一般啟動，會出現瀏覽器視窗；管理介面仍可顯示縮圖與放大 |
| 格子牆 | 管理介面首頁，以卡片網格呈現所有實例 |
| 放大檢視 | 點擊格子後的全螢幕即時畫面，可直接操作 |
| MJPEG | `multipart/x-mixed-replace` 連續 JPEG 串流，`<img>` 可直接播放 |

## 2. 系統總覽

### 2.1 系統情境

```
┌────────────────────────┐   HTTP (127.0.0.1:18790)  ┌──────────────────────────┐
│  使用者的瀏覽器          │ ───────────────────────▶ │  server.py                │
│  static/index.html      │  JSON API / JPEG / MJPEG  │  (ThreadingHTTPServer)    │
└────────────────────────┘ ◀─────────────────────── │   ├─ 實例管理 / 行程控制   │
                                                     │   └─ cdp.py (WebSocket)   │
                                                     └──────┬──────────┬─────────┘
                           子行程 + CDP (127.0.0.1:9300+)   │          │ 子行程 + pgrep
                                          ┌─────────────────▼─┐   ┌───▼──────────────┐
                                          │ Chromium 系列實例 │ … │ Firefox 實例      │
                                          │ profile: data/... │   │ profile: data/... │
                                          └───────────────────┘   └──────────────────┘
                                                     │
                                          data/instances.json（實例設定）
```

- 管理介面與瀏覽器之間只走本機迴路位址（127.0.0.1）。
- Chromium 實例透過 CDP 的 HTTP 端點（`/json/*`）做分頁管理，透過 WebSocket 做截圖、串流與輸入轉送。
- Firefox 實例只做行程層級的管理（啟動、關閉、開新分頁）。

### 2.2 使用者角色

| 角色 | 說明 |
|------|------|
| 操作者 | 在本機開啟管理介面的使用者，擁有全部權限（系統沒有登入與權限區分） |
| 開發者 | 維護或擴充本專案、直接呼叫 API 的人 |

## 3. 功能需求

### 3.1 實例管理（INST）

#### FR-INST-01：建立實例
- **描述**：操作者填寫瀏覽器種類、名稱、起始網址、Proxy、視窗大小、額外啟動參數、備註、是否嵌入模式，建立新實例。
- **前置條件**：所選瀏覽器已安裝（介面下拉選單中未安裝者為停用狀態）。
- **主要流程**：
  1. 系統產生 8 碼十六進位 `id`。
  2. 從 9300 開始分配一個未被其他實例使用、且目前未被佔用的 debug port。
  3. 寫入 `data/instances.json`。
  4. 若勾選「建立後立即啟動」，接著執行 FR-INST-04。
- **例外流程**：瀏覽器代碼不在支援清單時回傳 400。
- **相關角色**：操作者
- **預設值**：名稱留空時為「`<瀏覽器名稱> <序號>`」；嵌入模式在介面預設勾選。

#### FR-INST-02：編輯實例
- **描述**：修改名稱、起始網址、Proxy、視窗大小、嵌入模式、額外啟動參數、備註。瀏覽器種類與 debug port 不可修改。
- **主要流程**：更新 `instances.json`，不會自動重啟。
- **限制**：啟動相關設定（Proxy、視窗大小、嵌入模式、啟動參數）需重啟實例後才生效。

#### FR-INST-03：刪除實例
- **描述**：先關閉實例，再從清單移除。
- **主要流程**：介面會連續確認兩次：第一次確認刪除，第二次詢問是否一併刪除 profile 資料夾（`purge=1`）。
- **例外流程**：實例不存在時回傳 404。

#### FR-INST-04：啟動實例
- **描述**：以實例設定啟動瀏覽器子行程，並與管理器脫鉤（macOS／Linux 用 `start_new_session`，Windows 用 `CREATE_NEW_PROCESS_GROUP`），管理器結束時瀏覽器不會跟著結束。
- **主要流程（Chromium）**：
  1. 組合參數：`--user-data-dir`、`--remote-debugging-port`、`--remote-allow-origins=http://127.0.0.1`、`--no-first-run`、`--no-default-browser-check`、`--new-window`。
  2. 依設定加上 `--proxy-server`、`--window-size`（嵌入模式未指定時為 `1280,800`）、`--headless=new`，以及 UA 修正（FR-BRW-03）。
  3. 最後附上額外參數與起始網址（未設定則為 `about:blank`）。
  4. 最多等待 4 秒，直到 debug port 可連線。
- **主要流程（Firefox）**：見 FR-BRW-02。
- **例外流程**：找不到瀏覽器執行檔時回傳錯誤訊息，提示設定對應的環境變數（如 `CHROME_PATH`）。
- **冪等性**：已在執行中的實例不會重複啟動。

#### FR-INST-05：關閉實例
- **主要流程（Chromium）**：關閉此實例的所有 CDP 連線，請主行程結束，最多等 5 秒直到 debug port 釋放，逾時則強制結束。
- **行程來源**：若是本次管理器啟動的，使用記錄的行程；否則找出佔用 debug port 的行程（macOS／Linux 用 `lsof`，Windows 用 `netstat -ano`）。
- **主要流程（Firefox）**：找出命令列含該 profile 路徑的所有行程（macOS／Linux 用 `pgrep -f`，Windows 用 PowerShell 查 `Win32_Process`），請它們結束，5 秒後仍存在則強制結束。
- **結束方式**：macOS／Linux 先送 SIGTERM，逾時再送 SIGKILL；Windows 沒有 SIGTERM，一律以 `taskkill /T /F` 連同子行程強制結束。

#### FR-INST-06：重啟實例
- **描述**：依序執行 FR-INST-05 與 FR-INST-04。

#### FR-INST-07：全部啟動／全部關閉
- **描述**：依清單順序逐一對所有實例執行啟動或關閉。
- **例外流程**：動作不是 `start` 或 `stop` 時回傳 400，不會動到任何實例。

#### FR-INST-08：狀態偵測
- **描述**：判斷實例是否執行中，並在管理器重啟後仍能找回先前啟動的瀏覽器。
- **規則**：
  - Chromium：記錄的子行程仍存活，或 `GET /json/version` 有回應，即視為執行中。
  - Firefox：記錄的子行程仍存活，或 `pgrep` 找得到使用該 profile 的行程。

### 3.2 瀏覽器支援（BRW）

#### FR-BRW-01：偵測已安裝瀏覽器
- **描述**：依作業系統搜尋常見安裝路徑，並可用環境變數覆寫（見 `.env.example`）。
- **搜尋位置**：
  - macOS：`/Applications`、`~/Applications`
  - Windows：`%PROGRAMFILES%`、`%PROGRAMFILES(X86)%`、`%LOCALAPPDATA%`
  - Linux：`PATH` 中的執行檔名
- **輸出**：啟動時在終端機列出各瀏覽器的偵測結果，並提供 `GET /api/browsers`。

#### FR-BRW-02：Firefox 多開
- **描述**：以 `-profile <dir> -no-remote -new-instance` 啟動獨立的 Firefox。
- **主要流程**：每次啟動前重寫 profile 內的 `user.js`，關閉預設瀏覽器檢查與歡迎頁，並依 Proxy 設定 HTTP／HTTPS 或 SOCKS4／SOCKS5 代理。視窗大小用 `-width`、`-height`，嵌入模式用 `-headless`。
- **限制**：不提供分頁清單、縮圖、放大檢視與輸入轉送（Firefox 已移除 CDP）。

#### FR-BRW-03：嵌入模式 User-Agent 修正
- **描述**：headless Chromium 預設的 UA 含 `HeadlessChrome`，容易被網站擋。嵌入模式會執行 `<瀏覽器> --version` 取得主版本號，組出一般 Chrome 的 UA 帶入 `--user-agent`（Edge 另加 `Edg/<版本>`）。
- **例外**：Windows 上不做（`chrome.exe --version` 不會輸出版本）；使用者已在額外參數中指定 `--user-agent` 時也不覆寫。

### 3.3 畫面檢視（VIEW）

#### FR-VIEW-01：格子牆與即時縮圖
- **描述**：每個實例顯示為一張卡片，包含畫面區（16:10）、名稱、狀態燈、目前分頁標題、標籤（瀏覽器、嵌入或實體視窗、Proxy、分頁數）、備註與操作按鈕。
- **規則**：
  - 執行中的 Chromium 實例：約每 1.5 秒抓一次縮圖（JPEG 品質 60，寬度為格子寬 × 螢幕像素密度，上限 900px），只截目前可視範圍（含捲動位置）。
  - 已關閉的實例：顯示「已關閉」與啟動按鈕。
  - 執行中的 Firefox：顯示「不支援嵌入畫面」，卡片另提供「輸入網址開新分頁」。
  - 實例清單每 2 秒更新一次；編輯對話框開啟時暫停更新。

#### FR-VIEW-02：格子大小與搜尋
- **描述**：頂部滑桿可把格子寬度調整在 220–720px 之間，設定存在瀏覽器的 localStorage；搜尋框可依名稱或備註過濾。

#### FR-VIEW-03：放大檢視（即時串流）
- **描述**：點擊格子開啟全螢幕放大檢視，以 MJPEG 串流顯示即時畫面。
- **規則**：使用 `Page.startScreencast`（JPEG 品質 75，最大 1920×1200）。畫面沒有變化時，每 2 秒重送最後一格，用來偵測使用者是否已關閉串流。實體視窗模式開始串流前會先切到該分頁，否則背景分頁不會繪製。
- **結束**：按「✕ 縮小」，或在畫面外按 Esc，會中斷串流連線，伺服器端同時停止 screencast。

#### FR-VIEW-04：分頁操作
- **描述**：放大檢視中可切換分頁（下拉選單）、開新分頁（開啟 `about:blank` 並自動切過去）、關閉目前分頁。
- **例外流程**：只剩最後一個分頁時不允許關閉，提示改用卡片上的「關閉」。

#### FR-VIEW-05：導覽
- **描述**：可在網址列輸入網址後按 Enter 前往，也有上一頁、下一頁、重新整理。
- **網址正規化**：
  - 沒有寫協定的網址補上 `https://`。
  - `localhost`、`127.0.0.1` 開頭的補上 `http://`。
  - `data:`、`about:`、`chrome:` 等已有協定的網址保持原樣。

### 3.4 輸入轉送（INPUT）

#### FR-INPUT-01：滑鼠
- **描述**：把放大畫面上的按下、放開、移動、滾輪轉送給瀏覽器，座標以 0–1 的比例傳送，由伺服器換算成頁面座標。
- **規則**：
  - 移動事件至少間隔 50ms，有兩個以上請求還在處理時直接丟棄。
  - 支援左、中、右鍵，拖曳時帶 `buttons` 狀態，連點時帶 `clickCount`。
  - 停用放大畫面上的右鍵選單。

#### FR-INPUT-02：鍵盤特殊鍵與快捷鍵
- **描述**：Enter、Backspace、Tab、Esc、方向鍵、Delete、Home、End、PageUp、PageDown 以按鍵事件轉送，其中 Enter 帶 `\r` 以觸發表單送出。
- **快捷鍵**：Cmd 或 Ctrl 加 A／C／X／Z，對應 selectAll、copy、cut、undo 編輯指令。

#### FR-INPUT-03：文字、中文輸入法與貼上
- **描述**：一般字元、輸入法組字完成的文字（`compositionend`）、本機剪貼簿貼上，都以 `Input.insertText` 送出。
- **規則**：組字過程中不送出，避免重複輸入。

#### FR-INPUT-04：JavaScript 對話框自動處理
- **描述**：頁面跳出 alert、confirm、prompt 時自動按「確定」，避免嵌入模式下頁面卡住。
- **限制**：只對管理器已建立 CDP 連線的分頁有效（顯示過縮圖或放大過的分頁）。

## 4. 非功能需求

| 類別 | 需求 |
|------|------|
| 效能 | 縮圖更新約每 1.5 秒一次、清單約每 2 秒；放大串流在畫面有變化時即時推送；啟動實例最多等待 4 秒、關閉最多 5 秒後強制結束（以上為程式內預設值） |
| 安全性 | 管理介面預設只監聽 `127.0.0.1`，CDP 連接埠也只在本機；**系統沒有任何認證**，把 `HOST` 改成 `0.0.0.0` 等於讓區網內所有人都能完整操作你的瀏覽器（含已登入的帳號），不建議這樣做（啟動時會印警告）。所有端點檢查 `Host`／`Origin` 白名單與 `Sec-Fetch-Site` 擋 DNS rebinding／CSRF；`extra_args` 禁用覆寫隔離或關閉安全機制的旗標，網址只接受 http/https/about/chrome；request body 上限 1 MB；`data/` 與 profile 目錄權限 700、`instances.json` 600；停止實例前確認占用 debug port 的行程命令列含該實例 profile，避免誤殺 |
| 隱私 | `data/profiles/` 含 Cookie 與登入狀態，不可提交到版本控制或分享 |
| 可用性 | 介面支援亮色與暗色模式（跟隨系統），手機寬度也能使用；錯誤訊息以底部提示條顯示 |
| 相容性 | macOS 已實測（Chrome 159、Python 3.15）；Linux 依設計應可使用，但未實測；Windows 已實作行程管理的對應做法，但未實機測試（見第 6 節） |
| 可維護性 | 只使用 Python 標準函式庫，不需要 `pip install`；前端為單一 HTML 檔，不需建置流程、不引用外部 CDN |
| 併發 | 使用 `ThreadingHTTPServer`；修改實例設定的操作用一把全域鎖（`LOCK`）序列化；縮圖、串流、輸入、導覽不持有鎖，啟動瀏覽器時畫面不會卡住 |

## 5. 資料需求概述

系統不使用資料庫，以 JSON 檔保存實例設定（寫入時先寫暫存檔再改名，確保寫入完整）：

- `data/instances.json`：`{"instances": [Instance, ...]}`，欄位定義見 `docs/API.md` 第 4 節。
- `data/profiles/<id>/`：各實例的瀏覽器 profile，由瀏覽器自行管理。Firefox 另有管理器產生的 `user.js`。

執行期狀態（不保存）：本次啟動的子行程表（`PROCS`）、CDP 連線快取（`cdp.SESSIONS`）、UA 快取。

## 6. 限制與假設

**限制**

- Firefox 不支援縮圖、放大檢視、分頁清單與輸入轉送。
- 嵌入模式沒有聲音，無法使用檔案選擇對話框與拖曳上傳，遠端頁面複製的內容不會進入本機剪貼簿。
- 嵌入模式已修正 UA，但網站仍可能透過其他特徵偵測出 headless。
- Windows：
  - 行程管理已改用 `netstat`、PowerShell、`taskkill`，只用模擬的指令輸出驗證過解析邏輯，**未在 Windows 實機測試**。
  - 嵌入模式不會修正 User-Agent（FR-BRW-03）。
  - 關閉一律是強制結束，瀏覽器下次啟動可能會顯示「未正常關閉」的還原提示。
- 實體視窗模式下，視窗最小化或分頁在背景時，縮圖可能不會更新或逾時。
- `instances.json` 沒有跨行程鎖。同時執行兩個管理器（例如不同 `PORT`）會共用同一份資料，可能互相覆寫。

**假設**

- 管理器與瀏覽器在同一台機器上，由同一個使用者操作。
- 9300 以上的連接埠可以分配給 CDP 使用。

**待確認**

- 是否需要支援遠端存取（需要先加上認證機制）。
- 是否需要正式支援 Windows。

## 7. 驗收標準

| 需求 | Given / When / Then | 狀態 |
|------|---------------------|------|
| FR-INST-01、04 | Given 已安裝 Chrome，When 建立嵌入模式實例並立即啟動，Then 回傳 `running: true` 且有 1 個分頁 | ✅ 已驗證 |
| FR-INST-05 | Given 實例執行中，When 關閉，Then `running: false`，debug port 已釋放 | ✅ 已驗證 |
| FR-INST-03 | Given 實例存在，When 以 `purge=1` 刪除，Then 清單與 profile 資料夾都已移除 | ✅ 已驗證 |
| FR-INST-08 | Given 管理器重啟，When 查詢清單，Then 仍在執行的 Chromium 實例顯示為執行中 | ✅ 已驗證（實體視窗實例） |
| FR-BRW-01 | Given 未安裝 Firefox，When 啟動 Firefox 實例，Then 回傳「找不到 Firefox，請安裝或設定環境變數 FIREFOX_PATH」 | ✅ 已驗證 |
| FR-BRW-02 | Given 已安裝 Firefox，When 啟動兩個 Firefox 實例，Then 兩者各自獨立、可分別關閉 | ⚠️ 未驗證（測試機未安裝 Firefox） |
| FR-VIEW-01 | Given 嵌入實例執行中，When 請求縮圖，Then 回傳 JPEG 且內容為目前可視範圍 | ✅ 已驗證 |
| FR-VIEW-03 | Given 嵌入實例執行中，When 開啟串流 3 秒，Then 收到多張 JPEG | ✅ 已驗證（12 張） |
| FR-VIEW-04 | When 開新分頁，Then 回傳 `opened` 分頁 id 且分頁數加 1 | ✅ 已驗證 |
| FR-VIEW-05 | When 導覽到 `example.com` 或 `data:` 網址，Then 分頁網址隨之改變 | ✅ 已驗證 |
| FR-INPUT-01、02、03 | Given 頁面有輸入框，When 點擊輸入框、送出「你好abc」再按 Backspace，Then 輸入框內容為「你好ab」 | ✅ 已驗證（API 層） |
| FR-INPUT-* | When 在瀏覽器介面中實際以滑鼠點擊放大畫面、用輸入法打字，Then 行為與本機操作一致 | ⚠️ 未驗證（尚未在網頁介面實測） |
| 其他 Chromium 瀏覽器 | Edge、Brave、Vivaldi、Chromium 的啟動與嵌入 | ⚠️ 未驗證（測試機未安裝） |
| 錯誤處理 | When 請求缺少必要欄位、JSON 格式錯誤、動作不支援，Then 回傳 400 與具體的中文訊息；When 實例不存在，Then 回傳 404 | ✅ 已驗證 |
| FR-INST-07 | When 呼叫 `/api/bulk/foo`，Then 回傳 400 且所有實例狀態不變 | ✅ 已驗證 |
| FR-INST-05（Windows） | Given Windows，When 關閉實例，Then 以 `taskkill` 結束該行程樹 | ⚠️ 僅以模擬輸出驗證，未實機測試 |
