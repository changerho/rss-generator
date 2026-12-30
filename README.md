# Python RSS Generator V1.1.1

公開網頁轉換 RSS 2.0，供 Inoreader 免費版訂閱。既有小兔小安 RSS 網址不變。

## 快速開始（Windows）
1. 安裝 Python 3（含 Tkinter）及 Git for Windows。如果已安裝則跳過。
2. 在 PowerShell 進入想存放專案的資料夾，執行：
   ```powershell
   git clone https://github.com/changerho/rss-generator.git
   cd rss-generator
   .\start_manager.bat
   ```
   若之前已 clone，執行 git pull --ff-only 再執行 start_manager.bat。
3. 第一次同步 GitHub 前，確認 Git 已設定姓名/email，並在 Git Credential Manager 視窗登入有寫入權限的帳號。
4. 管理程式啟動後，先點「重新載入 GitHub」取得最新資料，再點「新增」。
5. 輸入名稱、唯一 ID（如 newtaipei）及公開網站網址，點「自動辨識」。在候選清單選擇規則，再切換「文章預覽」，核對標題、日期、連結；進階可手動填寫 CSS 或 XPath。
6. 點「儲存網站設定」保存在本機草稿，再點「同步 GitHub」明確確認發布。
7. 查看 [Actions](https://github.com/changerho/rss-generator/actions) 確認部署，使用 [訂閱清單](https://changerho.github.io/rss-generator/) 或選來源「複製 RSS 訂閱網址」。
8. 可點「更新雲端狀態」查看篇數、上次成功時間、新增數量、連續異常。

## 重要行為
- 視覺化管理工具是本機 Tkinter 桌面應用，而非公開寫入網站；不要求提供 GitHub Token，也不儲存憑證。Git 指令可能叫出 Git Credential Manager。
- 自動辨識為 HTML 結構候選及文章預覽，不是即時渲染原網站的點選覆蓋層。仍應手動確認選取規則。
- 設定草稿保存在 Windows LOCALAPPDATA/RSSGenerator/manager-draft.json。匯出 JSON 不會發布。
- 同步在暫存 clone 進行，當遠端 sources.json 與編輯起點不同會拒絕覆寫；可匯出草稿、重新載入再合併。若 push 因排程競爭失敗，重試即可；不強制 push。
- 停用或刪除來源停止後續擷取；已發布 XML 保留，以避免現有訂閱突然失效。已刪除來源不顯示於來源清單。
- 只收集公開標題、原始連結與可辨識日期，缺日期用首次發現時間。遵守 robots.txt，不繞過登入/付費牆/防爬限制。
- JavaScript 來源需在 .venv 安裝 Playwright：
  ```powershell
  .\.venv\Scripts\python.exe -m pip install playwright
  .\.venv\Scripts\python.exe -m playwright install chromium
  ```
- GitHub Actions 每小時第 17 分鐘執行（不保證整點），Inoreader 另有讀取頻率。擷取失敗仍保留上次成功 RSS，status.json 顯示異常，Actions 詳細日誌可查。公開儲存庫與 RSS 不可放公司內部或機密內容。

## HTTPS 憑證驗證（Windows）
V1.1.1 透過 truststore 使用 Windows 系統憑證信任庫，仍驗證 HTTPS 憑證與主機名稱。舊版使用者執行 git pull --ff-only 後重新執行 start_manager.bat，會安裝缺少的 truststore 套件。若公司代理伺服器憑證尚未受 Windows 信任，請洽資訊部；不要關閉憑證驗證或任意安裝憑證。若原始網站本身憑證錯誤，也會拒絕連線。

## 雲端擷取異常處理（2026-12-30）
- 魔鬼甄與天使嘉使用正式 HTTPS 部落格列表及 `/blog/posts/` 文章連結，不再追蹤舊網站導覽區；保留既有 bajenny.xml。
- 暫時性連線錯誤最多重試兩次（間隔 2、4 秒），一般 403、401、429 與 SSL 驗證錯誤不即時重試，限制性回應／robots 拒絕至少等待 24 小時再例行確認，遵循較長的 Retry-After；來源設定改變時重新驗證。
- 玩股網雲端回傳 403 時不嘗試換代理、瀏覽器繞過或登入；需網站開放合法 RSS/授權自動讀取，或使用官方站內訂閱。狀態頁面顯示實際 HTTP 錯誤及下次可重試時間。
- 擷取失敗仍保留上次成功的 XML；綠色 GitHub Actions 指的是部署成功，不代表所有來源成功。

## 測試
`python -m pip install -r requirements.txt`
`python -m unittest -v`
`python -m py_compile manager.py manager_core.py`
`python generate.py --preview`

## 現有訂閱
- 小兔小安：https://changerho.github.io/rss-generator/feeds/bunnyann.xml
- 聚財網繼續使用其官方 RSS。
