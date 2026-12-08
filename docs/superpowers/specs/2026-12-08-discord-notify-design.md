# 每週熱門榜推送 Discord — 設計

日期:2026-12-08
狀態:已核准

## 目標

每週排程抓完 GitHub 熱門榜、存回 repo 之後,自動把**前 10 名**推送到 Discord,
跟 Product_Hunt 每日排行**同一個頻道**。做法參考
`D:\ScrapyProject\Product_Hunt\notify_discord.py`。

## 已經決定的事

- 推前 10 名(榜上不足 10 個就全推)。一則 Discord 訊息最多 10 張卡片,剛好一則送完。
- 跟 Product_Hunt 共用同一個 webhook 網址。這個 repo 要另外設 secret `DISCORD_WEBHOOK_URL`
  (GitHub 不能讀別的 repo 的 secret,要 Eddie 自己再設一次)。
- 卡片用 GitHub 深灰色(`0x24292F`),webhook 名稱「GitHub 每週熱門」,跟 Product Hunt 的橘色卡片分開。

## 元件

### `notify_discord.py`(新檔)

只負責「把資料庫裡某一週的資料推到 Discord」,不碰抓取。

- `build_embed(row, snapshot_date) -> dict`:一筆資料轉成一張卡片。
  - 標題:`#<rank> <repo>`,點標題開 `url`
  - 內文:`description`;是 NULL 就留空;超過 300 字截斷加 `…`
  - 欄位(並排):`本週` → `⭐ +5,939`;`總星數` → `136,176`;`語言` → `language`,NULL 時不放這欄
  - 頁尾:`來源:GitHub Trending • <snapshot_date>`
- `send_weekly_top(webhook_url, snapshot_date, rows, top_n=10, post=requests.post, sleep=time.sleep) -> int`
  - 回傳實際送出的筆數。
  - 訊息開頭:`🔥 **[GitHub]** <snapshot_date> 每週熱門 Top <n>(本週共 <總數> 個上榜)`
  - 收到 429(限流)時,照 `retry_after` 等一次再重試一次。
  - 其他失敗(連線錯誤、HTTP ≥ 300、重試後仍 429)→ 丟出 `NotifyError`,讓程式以非 0 結束。
- `load_snapshot(db_path, snapshot_date=None) -> (snapshot_date, rows)`:讀指定日期,或最新一天。
- `main()`(CLI):
  - `python notify_discord.py` → 推最新一週
  - `--date YYYY-MM-DD` → 推指定週;`--top N` → 推前 N 名;`--db` → 指定資料庫
  - 沒設 `DISCORD_WEBHOOK_URL` → 印「未設定,略過」並以 0 結束(secret 還沒設時排程不會變紅)
  - 資料庫查無資料 → 以 1 結束
  - 推送失敗(`NotifyError`)→ 印錯誤並以 1 結束

## Workflow 順序

`.github/workflows/weekly.yml`(現有檔)的步驟改成:

1. 抓資料(不變)
2. 存回 repo(不變)
3. **新增**:`python notify_discord.py`,環境變數 `DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}`

推送放在最後,原因:

- Discord 出問題不會害資料沒存到。
- 推送失敗 → 整次執行變紅燈 → GitHub 寄信通知。(Product_Hunt 是推失敗也不報錯,這裡刻意不同。)
- 代價:存回 repo 失敗(像 2026-11-23)時,那週不會推。但那次本來就會收到失敗信。

## 測試(pytest,不連網)

`tests/test_notify_discord.py`,把 `post` 換成假函式,記錄送出的內容:

- 卡片欄位:標題、連結、星數格式(千分位、`+`)、description 為 NULL、language 為 NULL、超長截斷
- 只送前 10 名、依 rank 排序;不足 10 筆全送
- 開頭文字含日期與「本週共 N 個上榜」
- 429 → 等 `retry_after` 後重試成功
- HTTP 500 / 連線錯誤 → `NotifyError`
- `load_snapshot`:預設取最新一天、指定日期、查無資料
- `main`:沒設 webhook → 0 且不送;查無資料 → 1;推送失敗 → 1

## 不做的事

- 中文簡介、圖卡(之後另做)
- 推送失敗時重送、記錄「已推過」(重跑 workflow 會再推一次,可接受)
- 抓取失敗時推 Discord 告警(GitHub 已會寄信)

## 上線步驟

1. Eddie 設 secret:`gh secret set DISCORD_WEBHOOK_URL -R cebrau/GitHub_Hot`(貼上 Product_Hunt 用的網址)
2. 手動觸發一次 workflow,確認 Discord 有收到
