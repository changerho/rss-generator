# Python RSS Generator V1.0
把公開文章列表轉換成 RSS 2.0，提供 Inoreader 等 RSS 閱讀器訂閱。不需要本機伺服器。

## 訂閱
部署成功後，開啟 https://changerho.github.io/rss-generator/feeds/bunnyann.xml ，將網址加入 Inoreader → Add feed → Website。首次部署前該網址可能無效。

## 更新及設定
- GitHub Actions 每小時第 17 分鐘執行；亦可 Actions → Update RSS → Run workflow。
- 初始來源：小兔小安旅遊札記；公開首頁標題、原始文章連結及可辨識的發布日期。
- 聚財網請沿用其官方 RSS。
- 每個來源最多保留 50 篇，依原始文章 URL 去重；缺日期時以首次發現日期代替，並沿用舊日期。
- 修改 sources.json 可新增來源：id（網址檔名）、name、url、selector（xpath 或 css 擇一）、limit、minimum_items、可選 include_url / exclude_url 正規表示式、render_js。
- render_js 僅在網站允許存取且確有需要時使用。來源頁必須公開且遵守 robots.txt；若無法存取，不嘗試繞過登入、收費牆或網站防爬限制。
- 來源更新失敗且已有 RSS 時會保留前次成功結果，詳見 Actions 日誌；首次抓取失敗則不發布。
- 資料僅保留必要的公開標題與連結，不轉載全文。公開儲存庫不可放入機密或內部資料。

## 本機測試
`python -m pip install -r requirements.txt`
`python -m unittest -v`
`python generate.py --preview`
`python generate.py`
如果來源啟用 render_js：`pip install playwright` 並執行 `playwright install chromium`。

## 部署
設定 Settings → Pages → Source = GitHub Actions。工作流程需 contents:write、pages:write、id-token:write 權限。
GitHub 排程可能延遲，長期無活動時可能停用；Inoreader 的讀取頻率依其自身設定，無法保證整點即時更新。
目前不包含獨立圖形管理介面、RSS 原生自動偵測或登入頁面擷取。
