# 瀏覽器多開管理器（multi-browser-manager）

在同一個網頁介面裡，開啟並管理多個彼此獨立的瀏覽器：所有實例排成格子牆，各自顯示即時縮圖，點一下放大就能直接操作。

## 功能特色

- **一鍵多開**：每個實例使用獨立 profile，Cookie、登入狀態、擴充功能互不干擾，可以同時登入多個帳號。
- **格子牆 + 放大操作**：Chromium 系列瀏覽器在格子裡顯示即時縮圖，點擊後放大成即時畫面，可直接使用滑鼠、滾輪、鍵盤、中文輸入法與貼上。
- **嵌入模式**：瀏覽器在背景執行（headless），桌面不會出現一堆視窗；已自動修正 headless 的 User-Agent。
- **多種瀏覽器**：Chrome、Edge、Brave、Vivaldi、Chromium 支援完整功能；Firefox 支援多開、Proxy、開新分頁。
- **個別設定**：每個實例可設定起始網址、Proxy（HTTP / SOCKS）、視窗大小、額外啟動參數與備註。

## 技術棧

- 後端：Python 3.9 以上，**只用標準函式庫**（`http.server`、`subprocess`、自製 WebSocket client）
- 前端：單一 HTML 檔，原生 JavaScript，不需建置
- 瀏覽器控制：Chrome DevTools Protocol（CDP）
- 資料儲存：JSON 檔（`data/instances.json`），沒有資料庫

## 專案結構

```
multi-browser-manager/
├── server.py            # HTTP 伺服器、API 路由、實例生命週期
├── cdp.py               # WebSocket client + CDP（截圖、串流、輸入、導覽）
├── static/
│   └── index.html       # 管理介面
├── data/                # 執行後自動產生，不進版本控制
│   ├── instances.json   # 實例設定
│   └── profiles/<id>/   # 各實例的瀏覽器資料（含 Cookie、登入狀態）
├── docs/
│   ├── SRS.md           # 軟體需求規範書
│   ├── API.md           # API 規格書
│   └── STYLE_GUIDE.md   # 程式碼規範
├── .env.example         # 環境變數範例
└── .gitignore
```

## 快速開始

### 環境需求

- Python 3.9 以上（`python3 --version`）
- 至少安裝一種支援的瀏覽器（Chrome、Edge、Brave、Vivaldi、Chromium 或 Firefox）
- 作業系統：macOS（已實測）、Linux 與 Windows（已實作，未實機測試），見 [SRS 第 6 節](docs/SRS.md#6-限制與假設)

### 安裝

不需要安裝任何套件，取得原始碼即可：

```bash
git clone git@github.com:kaisam1975/multi-browser-manager.git
cd multi-browser-manager
```

### 執行

```bash
python3 server.py
```

啟動後終端機會列出偵測到的瀏覽器，接著用瀏覽器開啟 <http://127.0.0.1:18790>。

停止管理器：在終端機按 `Ctrl+C`。已啟動的瀏覽器**不會**跟著關閉，下次啟動管理器時會自動找回。

### 環境變數設定（選用）

只有要改連接埠，或瀏覽器裝在非預設位置時才需要：

```bash
cp .env.example .env        # 依需要修改
set -a; source .env; set +a
python3 server.py
```

或直接在指令前面設定：`PORT=9000 python3 server.py`。

## 使用方式

1. 按右上角 **＋ 新增瀏覽器**，選擇瀏覽器並填寫名稱。建議保持勾選「嵌入模式」。
2. 格子裡會出現即時縮圖；點擊格子即可放大操作。
3. 放大畫面的工具列可以切換分頁、開新分頁、輸入網址、上一頁、下一頁、重新整理。
4. 按 **✕ 縮小**，或在畫面外按 `Esc`，回到格子牆。
5. 頂部滑桿可以調整格子大小，搜尋框可以依名稱或備註過濾。

> 既有的「實體視窗」實例想改成嵌入：按 **編輯**，勾選嵌入模式，再按 **重啟**。用的是同一個 profile，登入狀態會保留。

## 已知限制

- Firefox 不支援縮圖、放大檢視與分頁清單（Firefox 已移除 CDP）。
- 嵌入模式沒有聲音，也無法使用檔案上傳對話框；遠端頁面複製的內容不會進入本機剪貼簿。
- 網頁的 alert、confirm 對話框會自動按「確定」。
- **系統沒有登入認證**，請勿把 `HOST` 設成 `0.0.0.0` 對外開放。伺服器會檢查 `Host`／`Origin` 白名單（只接受 `127.0.0.1`／`localhost`）擋 DNS rebinding 與跨站 CSRF；`extra_args` 不得使用會覆寫隔離設定或關閉安全機制的旗標（如 `--disable-web-security`、`--user-data-dir`）；`start_url` 只接受 http/https/about/chrome。`data/` 權限會自動收緊為 700。

完整清單請見 [SRS 第 6 節](docs/SRS.md#6-限制與假設)。

## 文件索引

- [軟體需求規範書 (SRS)](docs/SRS.md)：功能需求、非功能需求、限制、驗收標準
- [API 規格書](docs/API.md)：所有 HTTP 端點與資料模型
- [程式碼規範](docs/STYLE_GUIDE.md)：命名、工具、結構、錯誤處理原則

## 授權

[MIT](LICENSE)
