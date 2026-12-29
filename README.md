# IGDB Game Trend Radar

儲存庫：`danielet087/game-trend-radar-igdb-backend`。目前處理 Nintendo Switch（NS）、Nintendo Switch 2（NS2）與 PlayStation 5（PS5）的新作候選、人氣條件及平台別發售資料。公開月曆沿用 `danielet087/game-trend-radar`，Steam 與 IGDB 的原始人氣數不混成同一種分數。

## 資料放在資料庫

實際執行流程位於 Twitch 後端。每日回條與完整候選都從 Turso 主庫讀取；
收集後以版本檢查一次原子保存 master、upcoming 與 `persisted` 回條，網站直接讀主庫。
發布用共用的 `DatabaseWorkspace`：在暫存資料夾放主庫最新快照、改好三個檔再寫回，
不用 Git checkout、commit 或 push，也不需要 `FRONTEND_REPO_TOKEN`。
`persisted` 代表主庫保存成功，同一每日 slot 不會重複收集。
主庫讀不到或失敗時直接停止，不會以空候選重新開始。原始證據與壓縮主檔完整保存，
人工核對的名稱／語言／商品登錄檔（本倉庫 `data/`）繼續作為 Git 版本化設定。

## 收錄規則

- 每天重新調查未來 365 天的 NS／NS2／PS5 原生版本；使用平台別發售記錄，移植版不受遊戲全球首發日期較早影響。
- 發售後跟 Steam 一樣一直留在公開清單：2026-10-04（第一份公開主機月曆）以後的確切發售日都保留，未來 365 天只決定新加入哪些日期。更早的發售日從未公開，不補回。
- `hypes ≥ 30` 通過第一版人氣条件；20～29 保留觀察，低值及未知仍留在候選狀態。缺值不當成零。
- NS／NS2 另看 IGDB PopScore（`nintendo_backend/popularity.py`）：IGDB 頁面瀏覽（Visits）或「想玩」（Want to Play）任一項排進 NS／NS2 遊戲前 20%，也算通過人氣條件。比較範圍是 90 天前到一年後有確切 NS／NS2 發售日的正式遊戲（DLC、取消作不算）；PopScore 是 IGDB 每天重算的占比，所以看排名、不看固定數字。通過後一直保留（主資料的 `popscore_admitted_at`），之後排名下降也不會消失；只放寬 hypes 這一條，日期、內容與類型條件照舊。PS5 只看 hypes。
- 主機頁優先（2026-12-07 起，擁有者：「主機清單收不收這款 應該要看主機頁 如果沒有再參考IGDB」）：每個主機版本先看主機頁（PS5：IGDB 連到、台灣商店有賣的商品；NS／NS2：任天堂台灣／香港清單對到的商品，或日本 eShop 的商品），沒有主機頁才用 IGDB。主機頁寫了確切日期就用（台灣官方 → 日本 eShop）；主機頁明說還沒有日期（PS5 商店「推出日期尚未決定」或只寫年月；任天堂台灣日程的「發售日未定」或網站搜尋標示未定，而且日本 eShop 也沒有日期）就是「日期未定」，不放 IGDB 的日期。商品在賣、只是資料沒寫日期的不算未定。找到主機頁之後就一直跟著它（見「PS5 台灣商店資料」「NS、NS2 任天堂台灣與香港官網」）。
- 清單外也找主機頁（`catalog.store_page_versions`）：其他條件都符合（正式遊戲、沒取消、內容審查通過、人氣過門檻）、只差 IGDB 沒給視窗內確切日期的遊戲，也去找它的主機頁；IGDB 說在視窗前已經上市的版本不找，IGDB 沒列任何主機版本的遊戲不處理。人氣：hypes ≥ 30；NS／NS2 也可用 PopScore（門檻同上），主機頁給了日期的 NS／NS2 版本即使不在比較範圍，PopScore 達到同一門檻也算通過。多出來的請求（PS 商店、日本 eShop、美國 eShop 代碼頁）排在清單上的遊戲後面、hypes 高的先，用同一份每輪上限；任天堂台灣／香港清單本來就整份讀，不多請求。清單上的遊戲先比：清單外的遊戲跟清單上的遊戲對到同一個商品時，商品給清單上的遊戲。
- 擁有者指定的遊戲（`popularity.REQUESTED_GAMES`，2026-12-07：Twitch 帶進來的 7 款主機遊戲與 Exterminauts 的 PS5 版）：2026-12-08 起收進清單（`popularity.REQUESTED_LISTED`，跟「34 款」前端一起打開；網站的動態紀錄 `build_radar_insights.py` 與主機清單 `native.mjs` 讀得懂這種資料：`popularity_basis: owner_request`、只有月曆之前的日期、日期在視窗之後、IGDB 類型不是正式遊戲）。公開資料標 `listed_on_request: true`，網站看到這個才放寬類型與日期的檢查。還沒有任何確切日期（主機頁沒寫、IGDB 只有年份或未定）的照舊等日期，主機頁寫未定的照「日期未定」的規則。追蹤：每天的收集都會向 IGDB 查這幾款（發售日查詢找不到時也查；IGDB 沒有的那款略過，不算失敗），不看人氣、365 天視窗與 IGDB 的遊戲類型（The Witcher 3: Wild Hunt Remastered 在 IGDB 不是正式遊戲類型，擁有者要它的 PS5、NS2 版），日期在月曆第一天之前的版本也收（放 `earlier_releases`），`popularity_basis: owner_request`（PopScore 通過的照舊寫 `igdb_popscore`）。內容審查照舊。它們不算進 PopScore 的比較範圍（不影響其他遊戲的門檻）；找主機頁時排在清單外其他遊戲前面。
- 公開資料的 `popularity_basis` 標示上榜依據（`hypes`／`igdb_popscore`／`owner_request`），`popscore` 保存兩項數值與 `top_percent`（較好那項的排名，前 X%；不在比較範圍時為 `null`）。`source.popscore` 記錄比較範圍、門檻與上榜數，`nintendo_refresh_status.json.popscore_fetch` 記錄當天取得狀況；IGDB 當天取不到或回空時沿用前次保存的數值（`previous_values`），發布器也用保存的數值重算比對。
- 月曆只使用確切年月日；年、季度、月份與未定日期留在候選資料，不能補造發售日。
- IGDB 的日期只認上市（2026-12-22 起，擁有者：「3. 對」；`catalog.launch_records`）：每個版本只用「正式上市」（Full Release）和沒有狀態的記錄；兩種都沒有，才用「搶先體驗」（Early Access）那天。其他狀態（Alpha、Beta、先玩、關服、相容版、更新檔、取消、傳聞，以及 IGDB 以後新增的）都不算上市，也不會讓上市日不見。`nintendo_refresh_status.json.igdb_date_statuses` 記錄每個平台各狀態有幾筆。
- 每個平台的日期與地區分開保存。同日雙平台在前端合併顯示；不同日各自出現在對應日期。
- 依可取得的遊戲介紹、類型及分級內容排除以性愛色情為主要內容的作品；單純成人年齡分級、暴力、裸露或分級描述中的 `Strong Sexual Content`／`sex scenes` 不直接等同色情；需同時有 Erotic 題材與明確介紹或分級證據才自動排除。只有單一色情線索或缺少可判讀內容時保留待檢查。
- 卡片分為 PC＋主機、主機多平台、Steam 與主機；僅有同款遊戲的平台官方獨佔證據才顯示獨佔。NS／NS2 獨佔用紅色，PS5 獨佔用藍色。IGDB 目前只列單一平台時保留 `listed_only`，不冒充官方獨佔聲明。每日重查所有平台，日後新增平台會更新標示。
- 中文名稱優先使用 `data/chinese_names.json` 內已核對的官方繁中名稱，其次 IGDB 繁中名稱／明確標示中文的別名與先前已驗證名稱；簡中轉繁，未確認時保留英文。登錄資料同時綁定 IGDB ID 與英文全名，避免重製版、移植版、Cloud 版誤用名稱。

## 執行與資料

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m nintendo_backend.collect --output-dir output
python -m nintendo_backend.exclusivity --output-dir output
```

收集環境使用 `TWITCH_CLIENT_ID`／`TWITCH_CLIENT_SECRET`；API 使用 Twitch app access token。憑證只在 runner 使用，不存進 JSON、原始碼或日誌。失敗不發布不完整 catalog；429 有限退避後仍失敗就保留前次公開資料。

| 檔案 | 用途 |
| --- | --- |
| `nintendo_master.json` | 全部候選、平台／日期／內容證據、觀察狀態及更新歷史 |
| `nintendo_upcoming.json` | 通過資格且有確切日期的前端遊戲與平台別上市日期 |
| `nintendo_refresh_status.json` | 本輪完整性、數量、實際收集時間與發布回條 |

`--existing input/nintendo_master.json` 載入持久候選，重新查詢既有遊戲的平台與日期。`id` 使用 `igdb:<ID>`，不與 Steam app ID 衝突。

`nintendo_master.json` 搬往不投影到 Git、也不上網站的資料庫專用來源 `danielet087/game-trend-radar-igdb-backend@nintendo-state`（`scripts/state_store.py`）。前端來源還有這個檔時，它仍是權威，每輪照舊與公開檔一起發布，再把相同位元組鏡像到專用來源（鏡像失敗只警告）；backend 的 `scripts/move_nintendo_state.py retire` 確認三份（專用來源、前端資料庫、前端 Git）相同後移除前端這份，之後每輪先把候選主資料寫進專用來源（不可比已存的舊、保留列必須未變），再發布兩個公開檔。`restore` 可放回前端。讀不到候選主資料時一律失敗，不會當成第一次執行。

HTTP 成功但缺少遊戲時，先只補查缺失 ID（小批次，再逐筆），整輪最多 20 次補查 query，
仍受原有節流與時間上限約束。補查後仍缺少、但已有完整歷史且原本不在公開月曆的候選，
可保留整筆舊資料及原 `checked_at`；不更換 ID、不補造資料，也不重新標成今天已查。
下一輪仍會查詢該 ID。公開過的候選、全新 ID、HTTP 錯誤、重複或非預期 ID、格式錯誤不適用此例外。

這類收集明示 `complete=false`、`lookup_complete=false`、`ledger_complete=true` 與
`public_complete=true`：完整候選仍保留，這次公開的每筆遊戲都已重新驗證，但歷史候選尚有查詢缺項。
`source.game_lookup.unavailable_ids` 與 `unavailable` 保存缺失 ID、最後成功時間與查詢次數；
本次嘗試時間沿用回條的 `generated_at`。
主庫發布前會再次與最新候選及公開清單比對，確認保留資料完全相同且原本未公開，
才可交付其他正常資料；回條使用 `persisted_partial`／`published_partial`，不冒稱全部候選已更新。
每日排程仍在隔天重試；不新增密集重試。失敗狀態檔亦保留為 workflow artifact，方便查明是哪筆資料出問題。

既有每日收集流程同時處理中文名稱，不增加另一個排程。`--chinese-names` 可指定經核對的名稱登錄檔（預設 `data/chinese_names.json`）；這是人工驗證的官方名稱來源，不會自動爬取任天堂或發行商網站。每筆格式為 `igdb_id`、`name_en`、`name_zh_tw`、`source`、`url`，外層是 `schema_version: 1` 與以 `igdb:<ID>` 為鍵的 `games`。

只有通過月曆資格且尚無已驗證繁中名的遊戲才會查 Steam 名稱備援。必須有 IGDB 明示 Steam 服務的 AppID 或官方 Steam 商品網址；矛盾 AppID 不採用。先查官方 `appdetails` 繁中，再查簡中轉繁；檢查回傳 AppID、正式遊戲類型與實際中文名稱，不能因請求繁中仍回英文／日文就宣告成功。每輪最多 30 次串行請求、90 秒，遇 429 停止，網路失敗保留已有中文名。候選保存名稱來源、語區、身分證據與嘗試時間，下輪優先處理未嘗試或較久未查的遊戲，避免請求額度一直卡在前幾款。這條備援只補名稱，不使用 Steam 的平台、發售日期、Followers 或內容資格。

## 中文簡介與後續更新

公開資料提供 `short_description`、`short_description_en`、`short_description_language`、`short_description_source`、`description_source_url`。內容一律是 IGDB 原文，不自動翻譯。PS Store 和任天堂商店的介紹不公開也不保存（擁有者 2026-12-29）；遊戲有 Steam 版時，網站用 Steam 版的中文介紹。IGDB 優先使用 `summary`，空白時改用 `storyline`；英文同時保存於 `short_description_en`，日文不冒充英文。IGDB 原文是簡體中文時透過 OpenCC `s2tw` 轉為繁體，僅進行字形轉換。這些欄位只負責介紹，不改變遊戲內支援語言、日期、平台或收錄資格。

簡介階段還會核對商店頁是不是同一款遊戲，只用來補 PS5 的商店連結和中文名稱，不留頁面上的文字（`description_official` 只存網址、商品名稱和核對時間）。只處理已符合公開資格的遊戲，只調查既有發售、語言與名稱登錄檔已綁定同款商品的 Nintendo／PlayStation 台港精確商品網址，以及 PS5 遊戲在 IGDB 上自己連結的 PlayStation Store 商品或遊戲頁（改讀台灣繁中商店 `zh-hant-tw` 的同一個 ID，排在已核對商品之後），不搜尋全網，不把公告清單、豪華版或另一款遊戲的描述套用進來。PlayStation Store 頁以該 ID 本身的商品／遊戲資料為準：Sony 的英文固定名稱（invariantName）須與 IGDB 名稱或別名相符（續作羅馬數字與阿拉伯數字視為相同），英文顯示名稱也須相符，頁面列出平台時須含 PS5，商品須為標準版；商店介紹去掉試玩、購買、版本、特典、訂閱、語言支援、版權、網址等商店附註，商店自稱機器翻譯、不足 10 個中文字或是日文的介紹不採用（括號、引號裡的作品名與角色名、聲優名單「CV：小鹿なお」「聲優：…」不算，其餘部分假名占中日文字兩成以上才算日文，日文本文通常三成以上；判斷 IGDB 原文是不是日文也用同一條規則）。同一頁的中文遊戲名稱（去掉 ™、語言與平台標示；「英文 (中文)」取中文）只在遊戲還沒有自己的繁中名稱時補上，名稱來源標「PlayStation Store 台灣」，IGDB 不再連結該商品時不沿用。PS5 版還沒有台港商店連結時，這個已核對為同款遊戲的台灣商品頁也作為 PS5 版的商店連結（IGDB 通常只連到美國商店頁）；不再對到該頁時連結也一併移除。Nintendo 已核對的 14 位商品 ID 會先查登錄地區，再以相同商品 ID 查另一個台灣／香港中文商品頁，避免台灣頁尚未提供時漏掉既有香港中文。商品標題仍須匹配已核對名稱；頁面明列主機時也不能與 NS／NS2／PS5 版本矛盾。使用商品頁 JSON-LD 的完整介紹，不能只因搜尋結果有中文就當成已抓取成功。只有商品身分與實際中文內容都符合才算對到。官方商品文案出現中文與遊戲內新增中文支援是兩件事。

官方中文獨立到期檢查，不會因已有英文介紹或英文未變而永久跳過：還沒有官方中文的遊戲在上市前每 3 天查一次，上市後只要已用目前的網址查過就不再查（第一次出現就已上市的遊戲仍會查一次）；已有官方中文每週查。已核對的官方文案、商品身分及嘗試時間保存在完整主資料，沿用既有三檔發布流程持久保存。每輪最多 60 次官方請求、150 秒，遇限流停止，較久未查的作品下輪優先；暫時抓取失敗不清空已核實的官方中文。舊機器翻譯不作為中文來源。

`nintendo_refresh_status.json.description_enrichment` 顯示對到的商店頁數（`matched_page_count`）、請求與失敗數、限流狀態、英文備援數及無介紹數。流程不依賴翻譯 API、翻譯服務金鑰或本地翻譯模型。

## 自動更新

Cloudflare 的既有控制器每天台灣 **08:30** 派發獨立的 **Collect IGDB console catalog** workflow，原 Cron 字串保持不變。執行入口暫放於已有憑證的 [Twitch 後端 Actions](https://github.com/danielet087/game-trend-radar-twitch-backend/actions/workflows/collect-nintendo.yml)，每次 checkout 本倉庫的最新 `main`。本倉庫管理 IGDB 主機收集程式與測試，不需複製 Secrets，也沒有 GitHub 原生 cron。

可在上述 workflow 的 **Run workflow** 手動執行。`target_slot` 空白代表實際手動時間；Cloudflare 傳入每日原定 UTC slot。發布前會在 concurrency 內檢查持久回條，避免同一每日 slot 重複執行。第一次部署 workflow 會自動收集一次。

發布器只改三個 IGDB 主機 JSON，每次從主庫最新快照開始；別的收集器同時寫入時會重讀再套用（最多 8 次），不覆寫 Steam／Twitch 資料。完整候選與回條只存在主庫，不再寫進任何 Git 倉庫。

## 資料限制

IGDB `hypes` 是遊戲記錄的發售前關注數，跨平台不能拆成單一主機玩家人數。NS／NS2／PS5 支援與日期由各平台資料決定；向下相容不直接當成另一個原生版本。未有台灣資料時保留實際來源地區，不把其他地區日期標成台灣官方日期。

同一收集流程另讀取 IGDB `game_modes` 與 `multiplayer_modes`。公開資料保留遊戲模式的 ID／名稱，以及各多人模式原有的平台 ID、合作／分割畫面布林欄位與最大人數；只有型別正確的欄位可發布，缺少資料維持未知。這些證據供卡片的「多人」標示使用，不從遊戲名稱、分類、題材或摘要推定多人，也不把某平台的多人設定套用到其他平台。每次發布從完整 IGDB 原始資料重建比對，防止公開清單自行加上模式證據。

同一次讀取也帶回遊戲頁的資料：IGDB 自己的類型（`igdb_genres`）與題材（`igdb_themes`，不含只用於成人內容判斷的 Erotic）、開發商與發行商（`involved_companies` 中標為 developer／publisher 的公司）、系列（`franchises`），以及官方截圖、橫幅美術與預告（`media`：只留 IGDB 圖片 ID 與 YouTube 影片 ID，網址由網站組出，不會出現其他網域）。名稱保留 IGDB 原文，中文由網站對照；每份清單都有上限（類型、題材各 6、公司各 4、系列 2、截圖 8、美術 3、預告 3），因為主機清單檔每個月曆頁都會讀取。主檔保存的 IGDB 原始資料也只留到這些上限。

Nintendo 支援語言另由 `data/nintendo_languages.json` 保存已核對的官方版本資料。每筆同時綁定 IGDB ID、英文全名與 NS／NS2，並保存來源地區、官方網址、完整語言清單及實際核對時間；任天堂台灣商品資料優先。Steam 語言、IGDB 全遊戲語言、另一個平台版本不能填入 Nintendo 版本。若官方商品是本體加 DLC、Deluxe 等不同名稱版本，官方描述明確包含同一款本體，且原生平台與商品身分均已核對，就可登錄該商品的語言表，並保存官方商品名稱、商品 ID 及身分對應證據；獨立 DLC、其他作品與 Cloud 版仍需分別核對。香港或其他官區的資料保留來源地區，不據此宣稱台灣版本。官方只寫「Chinese／中文」時只確認中文，繁／簡仍為未知；只有完整官方清單才能將未列出的語言標為不支援。

既有收集流程載入這份登錄檔（`--nintendo-languages`），公開 `platform_language_support.NS／NS2`，發布前從本倉庫的可信登錄檔重建比對，防止公開清單自行宣稱確認。缺少證據的版本保留 `unknown` 與 `null`，不當成不支援；核對時間不會隨 IGDB 每日收集改成今天。這份登錄檔是已人工調查的官方快照，既有排程重用已核對資料，不自動重新爬取；2026-11-26 起，對到的任天堂台灣商品與香港 eShop 商品頁另由每天的收集自動讀語言（見「NS、NS2 任天堂台灣與香港官網」），讀到完整清單就用官網的，登錄檔只在讀不到時當備用。對不到商品的版本（例：只有合輯或加購版的）日後有變更，仍需更新登錄檔；未解項目的調查紀錄在 `data/nintendo_language_investigations.json`，不作為語言支援證據。

已核對的綑綁／Deluxe 商品另公開 `platform_editions.NS／NS2`，讓前端明示「本體＋擴充版」、「Deluxe 版」或「本體＋DLC」。登錄檔需明示 `edition_type`、`edition_label`、官方商品名稱與商品 ID，並提供 `identity_relation: base_game_included`、本體包含證據及官方證據網址；語言與版本標示分開保存。公開版本資料包含商品名稱、地區、商品網址及原核對時間，同樣由發布 gate 重新驗證。缺少已核對版本資料時不產生版本標示，不推定為普通本體版；日後原生 NS／NS2 對應改變或官方更改內容需重新核對。

NS、NS2、PS5 的月曆發售日期採用 IGDB 的平台別發售記錄；PS5 版有台灣 PlayStation Store 目前確認的發售時間、NS／NS2 版在任天堂台灣官網（軟體一覽、發售日程，或 2026-12-05 起網站搜尋背後的全部商品資料）上有台灣發售日時，改用台灣的日期（見下方「PS5 台灣商店資料」「NS、NS2 任天堂台灣與香港官網」）；NS／NS2 版沒有台灣日期時，2026-12-05 起先用任天堂日本的發售日，再用 IGDB（見「NS、NS2 任天堂日本」）。IGDB 確切日的 Unix timestamp 轉為 `Asia/Taipei` 後，使用換算出的台灣時區日期；同時保存原 IGDB 日曆日、Unix 秒、來源地區與換算結果。跨日換算也使用轉換後日期，但不宣稱這是台灣官方發售確認。只有年月日而沒有 timestamp 時保留該日期，不補造時刻；年、季、月及未定仍不能進入確切日期月曆。

比月曆第一天（2026-10-04）還早上市的版本不上月曆，但公開在 `earlier_releases`（2026-12-05 起，擁有者；例：Coral Island 的 PS5 版台灣商店 2023-11-14 上市），跟月曆那筆同樣的欄位、同樣的優先順序（台灣 → 日本 → IGDB），讓遊戲頁寫「已發售」和日期，不再寫「日期未收錄」。

公開資料的日期政策為 `source.release_date_policy: taiwan_store_then_igdb_taipei_v1`（台灣官方商店／官網的日期優先，其次是 IGDB 換算台灣時區）。有 timestamp 的日精度記錄使用 `date_basis: igdb_timestamp_taipei` 與 `timezone_status: converted_to_taipei`；只有日期的記錄使用 `igdb_calendar_day` 與 `date_only`。詳細頁標示 IGDB 與台灣時區，不將資料庫預設午夜換算的 08:00 當成實際解鎖時刻。平台選日仍按來源地區優先級（台灣、亞洲、全球、日本、中國、韓國、其他），相同優先級互相矛盾的日期保留候選、等待 IGDB 更正。

`data/nintendo_release_dates.json`／`data/playstation_release_dates.json` 保留歷史官方證據和已核對商品連結；`--taiwan-releases`／`--playstation-releases` 沿用作相容與商店連結來源，**不覆蓋月曆日期**：登錄檔是某一天的快照，日期改了也不會知道；會再回查的台灣商店資料才會蓋過 IGDB。中文名稱、各平台官方支援語言與版本商品身分仍使用各自已核對的登錄檔，Steam 日期流程維持原規則。

來源：[IGDB API](https://api-docs.igdb.com/)、各遊戲 Nintendo 官方商品頁。

## PS5 官方版本證據

PS5（IGDB 平台 ID `167`）沿用每日 08:30 同一收集器、hypes ≥ 30、未來 365 天與確切日／內容資格規則。保留既有 `nintendo_backend` 模組與三個 `nintendo_*.json` 傳輸檔名以相容候選歷史、收藏與跑馬燈；檔案現在涵蓋 NS、NS2、PS5，來源均是 IGDB。PS4 的向下相容不能生成 PS5 原生版本。

`data/playstation_release_dates.json` 與 `data/playstation_languages.json` 保存已核對的 Sony 官方 PS5 版本證據，分別以 `--playstation-releases`、`--playstation-languages` 載入；前者只提供已核對商店連結，不改日期。語言與版本資料仍由發布 gate 核對 IGDB ID、英文完整名稱、原生平台、商品身分與官方來源，香港語言資料保留香港標示。PS5 不沿用 Steam 或 NS／NS2 的語言與版本證據。

## PS5 台灣商店資料

每天的收集對已公開、有 PS5 版本、而且到期的遊戲查 PlayStation Store 台灣商店（`official_store`）：
- 只查 IGDB 自己連到的商品或 concept，改讀台灣商店的同一個 ID；**這個商品編號就是這款遊戲，不比對名稱**（2026-12-05 起，擁有者：「就不用名稱對應 只用商品編號」）。concept 裡的本體照商店自己的分類挑：含 PS5、正式遊戲（`FULL_GAME`）、標準版（版本類型空白或 `STANDARD`），不是 Demo、DLC、豪華版或只能下載試玩的好友通行證；concept 沒有 PS5 正式遊戲時，標準版的同捆（`GAME_BUNDLE`，例：雙人成行 PS4 & PS5、GTA VI）也算。剩下不只一個時，依序取有發售時間又有台灣價格的、商店標為 `STANDARD` 的、只有 PS5 的；還是分不出來就不採用。不搜尋猜測商品。concept 頁還沒有商品時，要有頁面顯示的 UTC 發售時刻。
- **台灣商店頁就是 PS5 版的日期**（2026-12-06 起，擁有者：「目前PS有商店頁 則以PS商店頁為主 PS商店頁 沒寫日期 那就是日期未定 如果沒有PS商店頁 則一樣用 IGDB來表示」）：
  - 商店寫了哪一天（`releaseDate` 是 `DAY_MONTH_YEAR`）就用那一天（時刻換算台灣時區），頁面顯示的 UTC 時間要一致（英文頁「9/3/2027 05:00 PM UTC」日/月/年、中文頁「2027/3/9 05:00 PM UTC」年/月/日，兩種都讀；補充3）。concept 是不是 PS5 版：頁面沒有說它只是別的平台的（concept 的平台清單有列就要有 PS5；PS5 的相容說明是空的、別的平台卻有說明的不算；頁面顯示的版本標題有寫就要有 PS5 版）。頁面也列了 PS4 版（跨世代）的 concept 不用它的日子（可能是 PS4 版的），寫「日期未定」的照樣採用。
  - concept 裡還沒有任何在賣的遊戲（例：Baptiste 只列 Demo）：用 concept 自己的日期。concept 頁上的本體沒帶自己的日期（例：Metro 2039）：concept 的每個商品都是 PS5 時，用 concept 的日期。
  - 商店沒寫哪一天（`COMING_SOON`「推出日期尚未決定」，或只寫年、季、月：`YEAR`、`QUARTER_YEAR`、`MONTH_YEAR`）：日期未定。PS5 不放 IGDB 的日期（月曆、`earlier_releases` 都沒有），改公開 `undated_releases`：`{platform: PS5, precision: undated, region: taiwan, source: official_registry, date_basis: taiwan_store_undated, store_release_type, official_source_url, official_source_name: PlayStation Store 台灣, official_verified_at, official_product_id, official_concept_id}`，網站寫「日期未定」。追蹤的主機版本都這樣沒有日期、其他條件都符合、IGDB 又連到一個 Steam 版的遊戲（例：Warhammer 40,000: Dark Heresy），另外放在 `undated_games`（欄位跟 `games` 一樣、`releases` 是空的），網站只在那款 Steam 遊戲的頁面顯示這個版本「日期未定」，月曆、卡片都不出現（擁有者 12-06：「PS5版月曆不出現 只出現在遊戲頁那邊」）；這些遊戲的台灣商店頁照樣每 3 天查，商店給了日期就回到 `games`。沒有 Steam 版的照一般沒有日期的遊戲處理（不發布）。
  - 沒有台灣商店頁（IGDB 沒連、或台灣沒賣）：照舊用 IGDB。
  - 12-06 07:30（UTC）以前查過、還沒上市（或沒有日期）的遊戲，再查一次（`STORE_DATES_SINCE`）；IGDB 的日期已經過了、但商店沒給過日期的版本也再查一次（例：歸零巡禮，商店只寫 2026，網站原本留著 IGDB 的 11/03）。
- 確認到的資料直接採用，排在 IGDB 前面：
  - 發售時間換算台灣時區當作 PS5 版的日期（`source: official_registry`、`region: taiwan`、`taiwan_release_confirmed: true`、`official_release_time_utc`）；IGDB 自己的日期與時間戳留在 `source_date`／`source_timestamp`，網站可以說明「原始 IGDB 日期為…，已依台灣官方日期修正」。`release_records` 仍是 IGDB 原始記錄。
  - PS5 語言：台灣商店的語言表（完整清單標 confirmed，只有標題標示的標 partial）；已核對登錄檔有完整清單、商店只有部分時，保留登錄檔。
  - PS5 商品名稱裡的語言（2026-12-06 起，擁有者「直接修」）：商店沒有完整語言表時，讀商品名稱結尾括號裡的語言（逗號或斜線分隔，結尾的「Ver.」「Version」去掉，例「(English, Korean, Japanese)」「(English/Chinese/Korean/Japanese Ver.)」），沒有中文也採用，一律只算列出的語言（partial）；同一個 concept 裡這款遊戲其他 PS5 版本（標準版以外的豪華版、同捆版；不含 Demo）名稱列的語言也算進來，任何一個版本列了中文就算有中文（例：Tropico 7 標準版只列英韓日、豪華版有 Chinese → 中文，繁簡待確認）。名稱只寫「Chinese」時繁簡未知。12-06 02:00（UTC）以前確認、語言沒有中文也不是完整清單的版本，再查一次。
  - PS5 沒有其他商店連結時，台灣商品頁就是 PS5 的商店連結。
- 美國商店頁（2026-12-08 起，擁有者在決定卡選「NS、PS5 都補美國頁」）：台灣商店沒有這個商品、或還沒查到（從沒查過、還沒回應）時，PS5 的 `platform_urls.PS5` 用 IGDB 連的美國 PS Store 商品或 concept 頁（`store.playstation.com/en-us/…`，只收 en-us，不多打請求；網站寫「PlayStation 商店（美國）」，台灣帳號不能在那裡買）。台灣商店有這個商品、只是平台或版本對不上時不用（同一個連結很可能就是錯的商品）。每次查台灣商店都記下台灣有沒有 IGDB 連的商品（`official_store.PS5.listed`）；12-08 10:30（UTC）以前查過、沒對到又沒記這個的遊戲，IGDB 連了美國頁就再查一次（`LISTED_SINCE`），在那之前照「台灣有商品」處理。`playstation_url` 不變（還是只有台灣、香港），簡介階段對到台灣商品頁時，那一頁照舊優先。
  - 免費 Demo 與可提前玩的版本（2026-12-05 起，擁有者：《進擊的巨人３》PS 商店頁有 DEMO 和提前 72 小時的數位豪華版）：確認到的商品頁資料（concept 頁、商品頁都會列出同一個 concept 的其他商品）裡，`storeDisplayClassification: DEMO` 的商品（只有一個時）是這款的免費 Demo；豪華版（`PREMIUM_EDITION` 或 edition 類型 `PREMIUM`）都是可能提前玩的版本，不管內容列表怎麼寫（2026-12-06 19:37 起，擁有者：《古墓奇兵：亞特蘭提斯遺跡》的豪華版內容只寫「基本遊戲」「巴黎逃犯服（率先解鎖）」，48 小時率先體驗只寫在它自己的頁面）；內容寫著提前玩（3-Day Early Access、搶先暢享(發售前72小時)、提前、先行）的排前面，最多看 3 個。再讀它們各自的台灣商品頁（zh-hant-tw，一個一個請求，算在同一輪 40 頁、120 秒內）：Demo 的 `releaseDate` 是上架時間；版本的 `releaseDate` 早於本體的發售時間才算提前玩（取最早開放的那個，名稱用中文頁的版本名，例：數位豪華版）。存在 `official_store.PS5.evidence` 的 `demo`／`early_access`；當天沒讀到它的頁面時，沿用上次同一個商品的資料，沒有就不放。公開為 `platform_demos.PS5`（`title`、`url`、`released_at`、`source`、`checked_at`）與 `platform_early_access.PS5`（`edition`、`title`、`url`、`starts_at`、`release_time_utc`、`source`、`checked_at`），跟商品資料一樣，商店沒有回答不一樣的內容就一直保留。豪華版自己的價錢（2026-12-06 起，擁有者：「豪華版價錢也附上」）：它台灣商品頁上它自己的購買按鈕（同一頁也列本體和 Demo 的價錢，只取這個商品編號的；會員價、兩個不同價錢都不算），存在 `early_access.price`，公開為 `platform_early_access.PS5.price`，格式同 `platform_prices`（`status` 是 `preorder`／`onsale`，特價時有 `original_cents`、`discount_pct`、`discount_ends_at`；`source_url` 是豪華版的商品頁）；頁面沒有價錢就不放。在這之前（2026-12-06 17:30 台灣時間）讀過、豪華版還沒有價錢的未上市版本，馬上再讀一次（`EDITION_PRICES_SINCE`；《進擊的巨人３》的豪華版 12/07 00:00 開放）。改成每個豪華版都讀之後，2026-12-06 20:15（台灣時間）前讀過、台灣商店已確認的未上市版本馬上再讀一次（`PREMIUM_EDITIONS_SINCE`）；有豪華版的遊戲每次檢查多讀 1～3 頁，一樣算在每輪 40 頁裡。
- 查詢時間表（每款各自計算）：還沒確認過的先查；上市前每 3 天一次，上市前 14 天內每天一次，上市日（或之後）再查（確認到商品的，之後在價格讀取期間內每 3 天讀一次，見「主機價格」；行事曆開始前就上市的版本也照這條；有免費 Demo 的，價格讀取期間過後也繼續每 3 天讀一次，商店不再列出就拿掉，這時不存價格，2026-12-24 起）。上市後台灣商店還沒有的，上市起 7 天內每天再查（2026-12-05 起；之前上市後只查一次，那時商店還沒上架就漏掉，例如 Hela、Waltz and Jam）；12-05 以前查過、上市 30 天內還沒確認到的，再補查一次。還沒上市或沒有 PS5 日期的，12-05 08:41（UTC，開始讀 Demo／提前玩版本、接受 IGDB 別名）以前最後一次查的，馬上再查一次（擁有者：能提前更新的就先更新），之後照原本的間隔。還沒確認到的版本（不論上市與否），12-05 13:00（UTC，改成只看商品編號）以前最後一次查的，再查一次。商品的相容資訊（`compatibilityNoticesByPlatform` 的 PS5 和 Common：`NO_OF_PLAYERS` 本機人數、`NO_OF_NETWORK_PLAYERS` 線上人數）存成 `players`（最多人數），公開在 `platform_play_modes.PS5`：本機或線上超過 1 人是多人，本機 1 人、線上沒有或 1 人是單人（2026-12-05 起，擁有者：Coral Island 的 PS5 要顯示「多人」）。已確認、12-05 15:10（UTC）以前查的、還沒存人數的，再查一次。排隊時 IGDB 完全沒給 PS5 日期的，用這款在月曆上的第一天排（進擊的巨人３ 照 12/10 排）。日期以網站目前顯示的 PS5 日期為準，台灣商店改日期就跟著改。IGDB 連到的商品換了就馬上重查。
- 商店有回答（確認、或商店沒有這個商品／頁面是別款遊戲）才算查過；伺服器錯誤、逾時、額度用完或限流不算，隔天再試，原本確認的資料保留。商店不再有這個商品就移除原本的資料，改回 IGDB（上市日當天或之後確認過的日期保留，只拿掉價格和 Demo）。
- 找到台灣商店頁之後就一直跟著它（2026-12-07 起，擁有者：「如果有主機頁 ... 之後就持續追蹤主機頁 IGDB 就不會去看了」）：確認過的資料（日期、日期未定、語言、Demo、提前玩版本）一直有效，直到商店回答不一樣的內容；讀不到（錯誤、額度用完、限流）時保留上次的結果。之前超過 14 天沒有再確認就改回 IGDB 的日期，這條拿掉了；只有商店明確回答沒有這個商品時才改回 IGDB。
- 每輪最多 40 頁、120 秒，遇到 429 整輪停；台灣查不到時另查香港，香港結果只當核對材料，不採用。
- 每款的查詢狀態與確認資料存在完整主資料的 `official_store`（不公開，PS5 與 NS 各一份）；發布 gate 用主資料裡的這份狀態重建，日期、語言、連結對不上就整批不發布。`nintendo_refresh_status.json.playstation_investigation` 記錄這輪到期與實際查詢的筆數、各結果數、採用台灣日期與語言的遊戲數。

## NS、NS2 任天堂台灣與香港官網

每天的收集讀這些任天堂官網資料（不跟轉址、不重試）：
- 任天堂台灣官網的 Switch 軟體一覽（`https://www.nintendo.com/tw/software/switch`，`nintendo_taiwan`，一個請求）：發售中與今後發售（約三個月內）的 Switch 遊戲，每款有台灣發售日與「對應中文」標示。
- 任天堂台灣與香港官網的發售日程（`https://www.nintendo.com/tw/schedule`、`https://www.nintendo.com/hk/schedule`，`nintendo_schedule`，各一個請求）：本月起的 Switch 與 Switch 2 遊戲，依日期排列，未定的放在「發售日未定」。台灣頁的日期就是台灣發售日；香港頁的日期只當核對，不採用。
- 任天堂台灣官網網站搜尋背後的商品資料（2026-12-05 起，擁有者要求；`https://www.nintendo.com/tw/api/search`，`nintendo_taiwan_search`）：任天堂台灣列出的所有 Switch、Switch 2 商品（約 4,800 個），也包括上面兩頁沒列的下載版小品（例如《像素英雄大混戰 Plus》），每個有 eShop 商品編號、台灣發售日（盒裝版、下載版取較早的那天；只寫年或月的算沒有日期）與支援語言。用「Switch」搜尋就是全部（每個商品的硬體都是 Nintendo Switch／Switch 2／Switch 2 Edition，後兩個算 NS2），新的在前、一頁 1,000 個，一天約 5 個請求、每頁間隔 1 秒。每一頁都讀到、筆數加起來等於總數才採用；少一頁就整份不用（不然沒讀到的商品會像是下架）。只有體驗版的商品不算。網頁連結用網站搜尋該商品名稱的頁面（`https://www.nintendo.com/tw/search?k=<名稱>`），那頁看得到日期。

比對（`nintendo_official`）：
- 同一個 eShop 商品編號（從縮圖路徑取得）的各筆是同一個商品；一覽上沒有編號的，併入同名的那一個商品。
- 先用軟體代碼比對（2026-12-05 起，擁有者要求；見下方「NS、NS2 軟體代碼」）：遊戲的代碼（IGDB 連的美國 eShop 頁、以及任天堂日本對到的商品）等於網站搜尋商品的 `softCode` 就是這款遊戲的商品；沒有一樣的，再看前 4 碼（同一套軟體的其他地區或語言版，例：Hela 美國 AA2RA、日本 AA2RB）。NS2 Edition 沿用 Switch 版的代碼，所以代碼不分硬體比，商品還是要在這個平台。同一個代碼也包含豪華版、好友通行證：取名稱對得到的那個，都對不到就取名稱最短的（本體），還是分不出來就改用名稱比。代碼對到的不看 60 天（代碼已經說明是哪套軟體；網站搜尋上 2025-09-09 這類整批的日期是舊商品的上架日，在月曆第一天之前，不會上月曆）。一個商品有遊戲用代碼對到，就只給代碼對到的遊戲（不只一款時給名稱也對得到的那款，否則都不給）。
- 代碼對不到（遊戲沒有代碼、或任天堂台灣沒有這個代碼）才用名稱比對：IGDB 名稱或別名、或遊戲的中文名稱，等於官網上的名稱（「中文 (English)」「中文／English」兩邊都算；2026-12-05 起，日文寫法的字跟台灣寫法視為相同，例：進撃＝進擊，兩邊都換成台灣寫法再比，台、余、芸、弁這類兩邊意思不同的字不換）；硬體要相同（Switch 對 NS、Switch 2 對 NS2）；一個商品只能對到一款遊戲、一款遊戲的一個平台只能對到一個商品；兩邊都有日期時，跟 IGDB 的日期、也跟任天堂日本的日期（有的話）都差超過 60 天就不用（亞洲版常跟日本同一天，2026-12-05 起）。差太遠的商品先排除再看是不是只剩一個，所以同名的舊商品（網站搜尋列出所有年份）不會擋住這款遊戲自己的商品。

對到的採用：
- 台灣日期：NS、NS2 版日期改成台灣頁上的日期（`official_source_name: 任天堂台灣官網`，只有日期；一覽、日程、網站搜尋有不同日期時用較早的那天，同一天時依一覽、日程、網站搜尋的順序取來源；IGDB 原本的日期留在 `source_date`）。台灣日期排在任天堂日本與 IGDB 前面。有「對應中文」標示（只有一覽有）、又沒有已核對的語言清單時，NS 語言記為「有中文、字體待確認」。每天整份重比：讀到的台灣頁上沒有了就移除、改回 IGDB；上市日當天或之後確認過的保留（之後官網就不列了）；讀不到的頁面保留它給的資料，不會因為幾天沒再確認就改回 IGDB（2026-12-07 起，同 PS5；之前是確認後 14 天）。
- 日期未定（2026-12-07 起）：台灣日程放在「發售日未定」、或網站搜尋標示未定（`releaseDateUndecided`）的商品，台灣頁又沒有任何確切日期時，這個版本記為日期未定（`official_store.<平台>.evidence.release_status: undated`）。日本 eShop 給了日期就用日本的日期；也沒有時不放 IGDB 的日期，公開在 `undated_releases`：`{platform, precision: undated, region: taiwan, source: official_registry, date_basis: taiwan_official_undated, store_release_type: UNDECIDED, official_source_url（日程頁，或網站搜尋該商品名稱的頁面）, official_source_name: 任天堂台灣官網, official_verified_at}`。月曆、卡片的規則同 PS5 的日期未定（追蹤的版本都沒有日期、有 Steam 版的遊戲放 `undated_games`，只在 Steam 遊戲頁顯示）。
- 一直跟著對到的商品（2026-12-07 起，擁有者：對到之後不因為某天的比對結果變了就換商品或改回 IGDB）：已經存了商品的版本，當天用名稱對到別的商品或沒對到時，還是用原本那個商品在當天清單上的那一筆（`nintendo_official.follow`）；清單上沒有它時保留原本的資料。只有軟體代碼對到另一個商品時，才換掉原本用名稱對到的商品（代碼對到的不換）；別的遊戲用代碼對到的商品不跟。`product.matched_by` 記錄怎麼對到的（`code`／`name`，用代碼對到過就一直算代碼）。
- 商品：對到的 eShop 商品編號存在 `official_store` 的 `product`。日程只列本月起的遊戲，所以之後沒再列出時保留原本的商品；只有軟體代碼對到別的商品才換掉（見上）。由商品得到：
  - 商店連結：香港 eShop 商品頁（`https://ec.nintendo.com/HK/zh/titles/<編號>`）是該平台的商店（`platform_urls.NS`／`NS2`）。台灣沒有自己的 eShop，任天堂台灣官網的建議售價也是標港幣。
  - 中文名稱：遊戲沒有自己的繁中名稱時（簡中轉繁的會被換掉），用官網名稱的中文部分，台灣頁優先、Switch 2 優先（`name_source: 任天堂台灣官網`／`任天堂香港官網`，`name_evidence.provider: nintendo_official`）。英文、日文、簡體的名稱不用。
  - 商店頁核對：香港 eShop 商品頁加入候選（排在已核對商品與 PS5 商店之後），沿用既有的頁面核對、每輪 60 頁與回查週期。
  - 支援語言（網站搜尋，2026-12-05 起）：網站搜尋給的語言清單存在 `official_store.<平台>.taiwan_languages`（綁商品編號；當天讀到網站搜尋、又對到商品時更新，搜尋沒列語言就清掉；沒讀到或沒對到時保留），公開為 `platform_language_support.<平台>`（`region: taiwan`、`source: 任天堂台灣官網`、網站搜尋該商品名稱的頁面、讀取時間），超過 30 天沒更新就不顯示。清單裡有英文和日文才當完整清單（沒列的語言＝不支援）；只有中文之類的短清單只算列出的語言，因為任天堂台灣有些商品只列中文（例：《寶可夢傳說 Z-A》Switch 版只列繁體中文，香港 eShop 商品頁列九種）。2026-12-05 抽查最近與即將發售的 60 個商品，跟香港 eShop 商品頁「對應語言」比，對得上的 49 個全部一樣；任天堂自家 2025 年起的商品 51 個裡有 3 個不同（2 個是台灣只列中文）。清單裡的名稱有不認得的就整份不用。
    順序：台灣的完整清單 → 香港 eShop 頁的完整清單 → 已核對的清單（登錄檔）→ 台灣的部分清單 → 香港 eShop 頁的部分清單 → 「對應中文」標示。台灣清單沒有中文、但「對應中文」標示、香港 eShop 頁或已核對清單說有中文時，不用台灣清單。台灣有完整清單的商品不再讀香港 eShop 頁的語言（簡介階段照常）。
  - 支援語言（2026-11-26 起）：讀香港 eShop 商品頁（`official_descriptions.parse_languages`）。頁面 JSON-LD 的遊戲名稱要等於這個商品在官網上的名稱、平台不能是另一台。詳細資料的「對應語言」列分得出「中文 (繁體字)」「中文 (簡體字)」，要跟 JSON-LD 的 `inLanguage` 一致（項目一樣多、中文一樣多），一致時就是這個商品的完整語言清單（沒有中文＝不支援中文）。有些頁面的伺服器 HTML 沒有這一列，只有 JSON-LD：有兩個 `zh` 記成繁中＋簡中（任天堂的中文只有「中文 (簡體字)」「中文 (繁體字)」兩項，有這一列的頁面每項各一個 `zh`），連同其他語言當成不完整的清單（沒列的語言不當證據）；只有一個 `zh` 記「有中文、字體待確認」；沒有 `zh` 不下結論。2026-11-27 以前讀到、只記成「有中文」的頁面會在下一輪重讀一次。任何對不上的都不採用。結果存在 `official_store.<平台>.languages`（綁商品編號；換商品就重讀），公開為 `platform_language_support.<平台>`（`region: hong_kong`、`source: 任天堂 eShop 香港`、商品頁網址、讀取時間），讀取超過 30 天就不顯示。上市前每 3 天讀一次、上市後每 7 天，沒讀過的先讀，每輪最多 50 頁；讀不到時保留上次的結果。已核對的完整語言清單優先；已核對的部分清單只讓給完整的頁面清單。NS 有任天堂台灣「對應中文」標示、頁面清單卻沒有中文時，保留「有中文」；兩邊都只說「有中文」時用台灣的。簡介階段與這一步共用同一份頁面快取，同一頁不會讀兩次。
- `nintendo_refresh_status.json.nintendo_taiwan` 記錄軟體一覽的讀取結果；`nintendo_official` 記錄各頁（含網站搜尋）的讀取結果、各平台遊戲數、對到、採用台灣日期、商店連結、價格、香港 eShop 語言與台灣語言清單（`taiwan_language_count`）的筆數、補上的中文名稱數、價格讀取，以及商品頁語言讀取（`languages`：到期筆數、請求數、各結果數）。

## NS、NS2 任天堂日本

NS／NS2 版沒有台灣發售日時，月曆改用任天堂日本的發售日，沒有才用 IGDB（擁有者 2026-12-05；`nintendo_japan`）。同一天回測已確認台灣日期、又查得到日本日期的 53 個版本：日本日期跟台灣一樣 44 個、IGDB 的 37 個，沒有 IGDB 對而日本錯的。日本是日本時間 0 點開賣；台灣日期跟日本的「日期」一樣 44 個、跟換成台灣時間（前一天 23 點）一樣的只有 5 個，所以直接用日本的日期，不換算時間。

- 來源：任天堂日本官網自己用的軟體搜尋（`https://search.nintendo.jp/nintendo_soft/search.json`）。先用日文名稱（IGDB 的 ja-JP 名稱，或含假名的別名）查，對不到的版本再用 IGDB 名稱查：一款一到兩次請求，每輪最多 150 次、每次間隔 0.5 秒，不跟轉址、不重試，遇到 429 就停。
- 比對：只算遊戲本體（下載版、實體版或兩者；不算 DLC、套裝），硬體相同（`1_HAC` 對 NS、`05_BEE` 對 NS2），名稱確切相同（同任天堂台灣的比法，Switch 2 另外接受「Nintendo Switch 2 Edition」字尾），而且只能有一個日期：有多個日期時只看跟 IGDB 日期差一年內的，還是不只一個就不用；檢查日一年以前的商品不算。商品頁 `https://store-jp.nintendo.com/item/software/D<編號>`；還沒上 eShop、只在發售表上的，來源是 `https://www.nintendo.com/jp/schedule/`。
- 頻率：上市前每 3 天查一次，最後 14 天每天，日期過後再查一次就不再查；沒有回應（錯誤、429、請求用完）的隔天再查，原本的資料保留。
- 使用：存在 master 的 `nintendo_japan`（不公開）；確認過的商品一直用，直到日本 eShop 回答不一樣的內容（搜尋有回應但沒有這個商品才拿掉；2026-12-07 起，之前是確認後 14 天內、或在日期當天或之後確認過的才用）。月曆那筆 `region: japan`、`source: official_registry`、`date_basis: japan_official_calendar_day`、`timezone_status: japan_official_date`、`taiwan_release_confirmed: false`，IGDB 原本的日期留在 `source_date`。台灣日期還是優先；日本日期比月曆第一天早的版本不上月曆。
- 軟體代碼（2026-12-05 起）：搜尋結果的 `icode` 是軟體代碼。遊戲有代碼（見下方）時先用代碼比（一樣的，沒有再看前 4 碼），同一天有幾個時取名稱對得到的、再取名稱最短的（不取豪華版）；代碼找到的日期不只一個又分不出來，或沒有代碼對到，才用名稱比。對到的商品的代碼也存起來（`product.code`），任天堂台灣的比對也會用。12-05 08:00（UTC）以前、上市後已經查過不再查的遊戲，代碼可能有幫助時再查一次：對到的商品沒存代碼，或沒對到但遊戲有代碼。
- 商店連結（2026-12-05 起，擁有者）：台灣、香港都沒有 eShop 商品、IGDB 也沒連台灣或香港的任天堂頁時，NS／NS2 的 `platform_urls` 用日本 eShop 商品頁（網站寫「任天堂 eShop（日本）」）。日本也沒有時用美國 eShop 頁（見下方「NS、NS2 軟體代碼」），順序是香港 → 日本 → 美國 → IGDB 遊戲頁。
- 只找一個月（2026-12-06 起，擁有者 21:05：「後端還會持續追蹤一個月 有沒有台灣、香港商店頁／則一個月後就停止追蹤 只保留日本商店頁」）：台灣、香港都沒有商品、日期是日本官方的版本，日本日期＋30 天那天還跟台灣、香港清單比對，隔天起不再比對（`JAPAN_ONLY_DAYS`，`collect.japan_only_done`）：之後台灣、香港上架也不換，日期留日本官方、商店留日本 eShop。每個版本各自算；清單照樣每天讀（其他遊戲要用），所以不省請求。
- 語言（2026-12-05 起，擁有者：任天堂台灣、香港都沒有語言資料時改用日本的）：搜尋結果的 `lang`（任天堂日本列的支援語言，例：`ja`、`en_US`、`zh_CN`、`zh_TW`、`pt_US`）存在商品裡（`product.lang`，沒列就是空的）。版本的語言完全沒有其他來源（已核對登錄檔、任天堂台灣、香港 eShop 頁、台灣「對應中文」標示都沒有）時，公開成這個版本的語言：`region: japan`、`source: Nintendo 日本 eShop`、來源是商品頁；網站認得每個語言時算完整清單，有不認得的只算列出的語言。12-05 13:00（UTC）以前查到商品、沒存語言的遊戲，再查一次。
- 遊玩方式（2026-12-05 起，擁有者：NS／NS2 也跟 PS5 一樣看商店的人數）：搜尋結果的人數——`player`（一台主機）、`lplayer`（本地通訊）、`nplayer`（網路），各寫成「1」「1~4」這樣——取每種的最多人數存成 `product.players`（`local`、`wireless`、`online`，沒列的是 null；全部沒列、或有一種格式不對就是 null）。追蹤中的 NS／NS2 版本、目前用得到的商品有人數時，公開在 `platform_play_modes.<平台>`：任一種超過 1 人是多人，一台主機 1 人、其他沒有或 1 人是單人（`source: Nintendo 日本 eShop`、來源是商品頁）。例：Coral Island NS2 一台 1 人、網路 1~4 人 → 多人。12-05 16:00（UTC）以前查到商品、沒存人數的遊戲，再查一次。
- 任天堂台灣的比對多一個日本日期當參考（見上）。`nintendo_refresh_status.json.nintendo_japan` 記錄到期數、查了幾款、請求數、各結果數，以及公開版本裡用日本日期的筆數。

## NS、NS2 軟體代碼

擁有者 2026-12-05：任天堂的商品先用軟體代碼比對，日本和台灣都適用，對不到才用名稱；還是找不到就定期看 IGDB 有沒有更新商品連結（`nintendo_codes`）。

- 來源：IGDB 連到的美國 eShop 商品頁（`https://www.nintendo.com/us/store/products/<slug>/`；`/store/products/`、`/US/store/products/`、舊的 `/games/detail/` 都換成這個網址）。頁面 Next.js 資料裡這個商品（`urlKey` 等於網址的 slug）的 `productCode`，例：`BEEPAA2RA`＝硬體（HAC Switch、BEE Switch 2）＋P＋5 碼軟體代碼（AA2RA）。任天堂日本搜尋的 `icode`、任天堂台灣網站搜尋的 `softCode` 是同一個 5 碼代碼。12-05 抽查：IGDB 有連美國頁的 Switch 遊戲 108 款，106 款讀得到代碼；台灣比對多對到 19 個版本（NS2 Edition 5 個，其他 14 個多半是名稱不同），原本對到的不變。
- 頻率：每個連結讀一次，讀到的代碼在 IGDB 還連著這頁時一直有效（IGDB 拿掉或換掉連結，代碼跟著拿掉）。IGDB 每天重讀，新增或換掉的連結當天就讀。沒有回應（錯誤、逾時、429）的隔天再讀；頁面不在了或沒有代碼的，7 天後再讀。只讀公開的 NS／NS2 遊戲，即將上市的先讀；每輪最多 120 頁、每頁間隔 1 秒，遇到 429 整輪停，額度用完的下一輪再讀。
- 語言（2026-12-08 起，擁有者：「最後的網是日本 eShop，再多補一個網加上美國 eShop」；例：Hitman: Absolution 的 Switch 版台灣、香港、日本都沒賣）：同一頁這個商品的 `supportedLanguages`（頁面上的「Supported languages」，例：`English`、`British English`、`Latin American Spanish`、`Simplified Chinese`）存在 `languages`（`{代碼: [語言名稱]}`）。商品跟著代碼的硬體對到版本（HAC＝NS、BEE＝NS2）。版本的語言完全沒有其他來源（已核對登錄檔、任天堂台灣、香港 eShop 頁、台灣「對應中文」標示、日本 eShop 都沒有）時，公開成這個版本的語言：`region: north_america`、`source: 任天堂 eShop 美國`、來源是美國商品頁；網站認得每個語言時算完整清單，有不認得的只算列出的語言；IGDB 連的同一版本的幾頁清單不一樣時不用。12-08 以前讀過、有代碼的頁面再讀一次拿語言；商品沒列語言的頁面 7 天後再讀，直到列出來；再讀時頁面不在了，代碼照樣保留。
- 存在 master 的 `nintendo_codes`（不公開；`{igdb_id, links: {網址: {codes, languages, checked_at, attempted_at}}}`，12-08 以前讀的沒有 `languages`），發布 gate 用同一份重建，存的內容對不上就整批不發布。代碼只用來比對，比對的結果（台灣日期、商品）照原本的規則檢查。`nintendo_refresh_status.json.nintendo_codes` 記錄到期的連結數、請求數、各結果數，以及公開遊戲裡有代碼的款數、美國頁列出語言的款數（`games_with_languages`）。
- `nintendo_refresh_status.json.nintendo_languages`（2026-12-08 起）：公開的 NS／NS2 版本各有幾個（`version_count`）、幾個沒有語言（`unknown_count`，遊戲頁的「語言待確認」）、各地區的清單給了幾個（`regions`：`taiwan`、`hong_kong`、`japan`、`north_america`，或已核對登錄檔的地區）。某個來源讀不到時，待確認的數字會一下子變多。
- 用遊戲名找美國 eShop 頁（2026-12-08 起，擁有者在決定卡選「NS、PS5 都補美國頁」；例：Wish Upon A Llama 主機版 12/9 上市，前一天商店欄還是 IGDB 遊戲頁）：IGDB 沒連任何任天堂頁的遊戲，當天讀完任天堂台灣／香港清單和日本 eShop 之後，台灣、香港、日本都沒有商品的 NS／NS2 版本，用 IGDB 名稱組美國 eShop 網址讀一次（`nintendo_codes.guesses`）：名稱轉小寫、`&` 換 and、`+` 換 plus、重音和撇號拿掉，其他符號換成 `-`，接 `-switch`（NS）或 `-switch-2`（NS2）；遊戲也有 NS 版時，NS2 另外試 `-nintendo-switch-2-edition-switch-2`（Switch 2 Edition）。頁面上這個商品要是這款遊戲才算（`accept_guess`）：代碼是這個硬體的完整遊戲（HAC／BEE＋P，DLC、套裝沒有這種代碼）；頁面有商品名稱時，要是遊戲的名稱或別名（NS2 可多「Nintendo Switch 2 Edition」）；頁面有發售日時，要在版本日期前後一年內（版本沒日期時，不能比今天早一年以上），所以同名的舊遊戲不算。找到的頁跟 IGDB 連的頁一樣存在 `nintendo_codes`，代碼拿去對台灣、香港、日本（隔天起），語言是最後一層；同一版本當商店連結時排在香港、日本後面。沒找到的：版本日期前 14 天起每天找、更早每 3 天找一次（沒有日期也是 3 天），日期後 30 天停止（同 `JAPAN_ONLY_DAYS`）；排在 IGDB 連的頁後面，算在同一輪 120 頁裡。`nintendo_refresh_status.json.nintendo_codes.guess_outcomes` 記錄這些頁的結果。IGDB 本來就連的美國頁，現在也照代碼的硬體當該版本的商店連結（網站從「Nintendo 官網」改寫「任天堂 eShop（美國）」）。
- `nintendo_refresh_status.json.store_pages`（2026-12-08 起）：公開的 NS／NS2／PS5 版本各有幾個（`version_count`）、幾個沒有商店頁（`without_store_count`，遊戲頁連的是 IGDB 頁）、其中 30 天內上市的（`without_store_soon_count`）、幾個用美國商店頁（`us_store_count`）。之後幾輪「用美國頁」變多、「沒有商店頁」變少。
- `nintendo_refresh_status.json.store_page_candidates`（2026-12-07 起，見「收錄規則」的主機頁優先）：清單外找主機頁的遊戲數（`candidate_count`）、這輪實際查到的（`checked`：PS 商店、日本 eShop、美國 eShop 代碼頁、任天堂台灣／香港清單各幾款）、IGDB 沒給視窗內日期、靠主機頁日期上清單的遊戲（`listed`：各版本的日期與來源地區，NS／NS2 記 `matched_by`；`new` 是這輪新上的）、其中 NS／NS2 用名稱對到的（`listed_by_name`，留給之後討論 60 天規則）、日期未定的版本（`undated`：`shown` 是 `list` 在清單上／`steam_page` 只在 Steam 遊戲頁／`none` 不顯示）、擁有者指定遊戲的現況（`requested`：`shown` 與沒上清單的原因）。

## 主機價格

- 讀取期間（2026-12-06 起，擁有者：「以最新平台一個月後 就刪掉遊戲價格」「從NS2平台被抓到要準備上市的時候 之前舊平台價格就要開始追蹤」）：一款遊戲的所有版本一起算，從有版本確定上市日（只標月、季、年的不算）還沒到，到最晚的版本上市日（台灣日期）加 30 天為止；期間內每個版本的價格都讀（很早以前上市的舊版本也重新讀），期間外都不讀。主機版的日期用網站顯示的日期（包括行事曆開始前就上市的，例：Coral Island PS5 2023-11-14）；Steam 版的日期這裡不知道，用 IGDB 的 PC 日期代替、多算 7 天（Steam 晚幾天上市時還在期間內）。`official_store.price_until`。網站上什麼時候顯示由前端照同一個期間決定。
- NS、NS2：期間內的遊戲，每天用香港 eShop 的價格服務（`https://api.ec.nintendo.com/v1/price?country=HK`，一次 50 個商品、每輪最多 6 個請求、遇到 429 就停；`nintendo_eshop`）讀對到的商品，港幣：原價、正在進行的特價與結束時間、預購。還沒開賣但已經標價（`unreleased`，2026-12-06 起，擁有者：「未發售但已標價 "HK$148" 就好」）也採用，`status` 寫 `unreleased`；沒有標價或查不到就不顯示；讀不到時保留上次的價格。
- NS、NS2 改寫台灣 eShop 的台幣（2026-12-22 起，擁有者：「1. 對　2. 看不到」）：同一批商品每天再用 `country=TW` 問一次（台灣和香港的商品編號相同，`NintendoPriceClient(country="TW")`），另外存成 `official_store.<平台>` 的 `taiwan_price`、`taiwan_price_checked_at`，不蓋掉港幣價。台灣有價就公開台幣（`currency: TWD`、`source: 任天堂 eShop 台灣`），沒賣才公開港幣；香港沒賣、台灣有賣的也公開台幣。台灣那次沒問到就沿用前一次的，最多 7 天；台灣回答沒賣，當天換回港幣。商店連結（`source_url`、`platform_urls`）照舊是香港的，因為台灣的商品頁打不開。`nintendo_refresh_status.json.nintendo_official` 的 `taiwan_price` 和每個平台的 `taiwan_price_count` 記錄讀取結果。
- NS、NS2 只在日本 eShop 賣的版本（台灣、香港都沒有商品，商店按鈕是「任天堂 eShop（日本）」；2026-12-06 起，擁有者：「用日圓」）：期間內每天用同一個價格服務（`country=JP`，`NintendoPriceClient(country="JP")`）讀這些商品，日圓（金額跟港幣一樣存成百分之一單位），存在 `nintendo_japan.<平台>`（`price`、`price_checked_at`、`price_nsuid`，綁商品編號；換商品就不沿用），公開成 `platform_prices.<平台>`（`currency: JPY`、`source: 任天堂 eShop 日本`、日本 eShop 商品頁）。`nintendo_refresh_status.json.nintendo_japan_prices` 記錄讀取結果。
- 匯率（2026-12-06 起，擁有者：「幫我定期抓匯率 港幣換台幣 日圓換台幣」）：每輪收集讀 fawazahmed0 的 currency-api（CC0、免金鑰、每天更新；jsDelivr 位址和它自己的備援 `latest.currency-api.pages.dev` 各一次，用日期較新的），港幣、日圓各換新台幣。存在主資料的 `exchange_rates`（讀不到的幣別沿用上次的），公開成 `nintendo_upcoming.json` 的 `exchange_rates`：`{HKD: {twd, date, source, source_url, checked_at}, JPY: {…}}`；網站在港幣、日圓價格旁寫「約 NT$」，匯率超過 7 天就不寫。`nintendo_refresh_status.json.exchange_rates` 記錄讀取結果。
- 實際開賣時間（2026-12-22 起，擁有者：「2. 對」；`nintendo_launch`）：eShop 只公布哪一天，不公布幾點開賣。價格服務會附上優惠從什麼時候開始，上市就打折的商品，那一刻就是開賣的時間。三個條件都符合才收：正在賣（`onsale`）、開始時間已經過了、離網站的上市日（台灣 0 點）前後 36 小時以內。第一次量到就固定，之後的特賣不會蓋掉；上市日後來改到 36 小時以外就丟掉重來。台灣、香港的時間在上面問價格時順便讀；兩區都沒量到的版本，從上市前 2 天到上市後 30 天再問日本（`nintendo_japan` 的商品）和美國（美國 eShop 商品頁的 `nsuid`，`nintendo_codes`）。存在主資料的 `nintendo_launch.<平台>`，公開成 `platform_on_sale.<平台>`（`time_utc`、`region`、`basis: launch_discount`）。不顯示在網站上，也不改任何日期；`nintendo_refresh_status.json.nintendo_launch_times` 照每條上市時間規則記錄量到幾款、日期對幾款、跟網站的時間差幾小時。
- 每小時看開賣沒（2026-12-26 起，擁有者 2026-12-22：「5. 想要」；`nintendo_watch`）：大多數商品上市時沒有打折，上面那個辦法量不到。上市日前一晚的 22:05 到 04:05，Twitch 後端的 `watch-nintendo-launches.yml` 每小時向價格服務問一次：先問台灣，台灣沒賣的問香港，只有日本賣的問日本；還沒開就再看兩晚。前一個小時還沒開（`unreleased`、`preorder`）、這個小時開了（`onsale`），就記下這個小時；中間漏看一次就不記，不猜。沒有遊戲要上市的晚上不發請求，遇到 429 當晚就停。名單由每天 08:30 的收集寫（未來三晚），結果也由它收進同一個 `nintendo_launch`，`basis` 寫 `hourly_watch`。兩個檔案放在 GitHub Actions 的 cache，不經過資料庫。同一個商品也有上市優惠的開始時間、而且兩者差一小時以內，改用優惠那個（準到秒）；差超過一小時留每小時看到的，記在 `nintendo_launch_times.disagreements`。`nintendo_refresh_status.json.nintendo_watch` 記前一晚看了幾次、漏幾次、幾個請求、有沒有 429、哪些版本開賣了。手動試：`python -m nintendo_backend.nintendo_watch --probe TW:70010000112022`（不存任何東西）。
- PS5：台灣 PlayStation Store 商品頁上這個商品自己的購買按鈕價格（新台幣，含特價與結束時間、預購）；只有 PS Plus 會員價、兩個不同價格，或是 concept 頁（還沒有商品）時不採用。跟日期同一次讀取；上市後在讀取期間內每 3 天讀一次，只更新價格，上市日確認過的日期不受影響。
- 公開資料：`platform_prices.<平台>`（`currency`、`final_cents`、特價時另有 `original_cents`、`discount_pct`、`discount_ends_at`，加上 `status`、`source`、`source_url`、`checked_at`）。價格只在確認後 7 天內顯示；特價結束後顯示原價。價格與商店、名稱一樣由主資料裡的 `official_store` 重建，發布 gate 會比對。

完整候選量較大時，發布器會將 `nintendo_master.json` 保存為 `gzip-base64` 傳輸封裝（含 SHA-256 與解壓後位元組數）。候選、原始證據、平台歷史與已查狀態全部保留；下一輪 `load_existing` 校驗及解碼後使用相同完整資料。小型舊 JSON 仍可直接載入；公開 `nintendo_upcoming.json` 與回條保持可讀 JSON。封裝不是截斷或刪除候選，也不改變日期／語言發布驗證。
