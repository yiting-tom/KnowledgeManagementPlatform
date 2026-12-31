# A1：共用契約與兩個介面（初稿）

| | |
|---|---|
| 狀態 | 初稿，待全團隊審閱。審閱通過即為里程碑 M0 |
| 版本 | 0.14-draft（2026-12-18） |
| 依據 | `design-notes.html`。本文每條規範後面的 `[Dn]` 指該文件的決策編號 |
| 範圍 | 共用契約、id 與指紋、type registry、框架層不變量、plugin 介面、access envelope |
| 不在範圍 | 各階段的 payload schema 細節（alpha，由 B 組在實作中定）、審核介面、各協定 binding 的細節、儲存與部署；agent（含 agent context，改由另一個團隊開發 [D173]） |

**用語**：「必須」「不得」「應」「可」依 RFC 2119 的 MUST、MUST NOT、SHOULD、MAY。

**語言**：平台、plugin 一律使用 Python [D97]。（agent 已不在範圍 [D173]。）程式碼為型別標註的示意，規範以文字為準。

**三種註記**：本文條文是目標契約。條文後的「**實作現況**」註記說明 2026-12-09 的程式做到哪裡（對照 `packages/kmp-platform/src/kmp_platform/`、`packages/kmp-sdk/`），不降低條文的要求。「**提案中**」註記指向尚未確認、未實作的 OpenSpec 變更，不是現行契約。「**已移除／已取代**」保留原條號，原文見 0.10-draft（git commit `38b7e1b`）。

## 修訂紀錄

| 日期 | 版本 | 改了哪些節 | 依據 |
|---|---|---|---|
| 2026-12-30 | 0.14-draft | 第 4 節與第 6 節第 2 點的實作現況：project 層級的審核政策已實作。條文不變。5.1：plugin 名稱 `review_policy` 保留給平台 | D291 |
| 2026-12-30 | 0.14-draft | 第 4 節、3.4、5.2、5.4、7.1 的實作現況：審核疊加層已實作。條文與紀錄的形狀不變。5.1：plugin 名稱 `human` 保留給人補上的內容 | D288 |
| 2026-12-28 | 0.14-draft | 第 2 節：`core/relation@1` 的 `related` 可以只有一個成員。`same`、`conflict`、`supersede` 仍至少兩個。已存在的紀錄都仍合格。5.1：manifest 增加選填的 `check_notes` | D258 |
| 2026-12-25 | 0.14-draft | 第 6 節的實作現況：加工時另外產生四個平台部件，`okf_`、`rag_` 開頭的部件名保留給平台，向量只建在 `rag_chunks` | D237 |
| 2026-12-25 | 0.14-draft | 第 6 節與 7.3：版本分兩層，內容版本與加工版本。版本字串改為 `<內容版本>-b<N>`，embedding 不在發佈時做，`released` 指向完成的加工版本 | D235、D236 |
| 2026-12-24 | 0.14-draft | 文件整理（版本不變）：1.3 的 locator 加選填的 `label`，`lineage.locators` 合併到容器時保留 `kind` 與 `label`。5.2 的 handle 表加 `ctx.embed` | D221、D231 |
| 2026-12-18 | 0.14-draft | 第 2 節：`core/relation@1` 與 `core/knowledge.insight@0` 的 payload，schema 在 `kmp.types`、框架驗證。5.1：Cluster、Synthesize 的輸出疊在單元之上的實作現況。5.4 第 1 點：`project` 單位也可用於 Synthesize。5.5：Synthesize 的補充 | D197–D204 |
| 2026-12-10 | 0.13-draft | 文件整理（條文不變）：第 7 節開頭改記 D179（取用經 MCP）；第 6 節與 7.3 的實作現況改寫成部件發佈的最小版本與 MCP 示範；8.1–8.3 縮成一句，8.4 的義務表移到 `docs/interfaces/interface-agent-team.md` 第 6 節；10.2–10.10 移到 `docs/archive/A1-review-history.md`；名詞改為 pipeline 提供者、取用方 | D179；需求方同意的文件整理計畫 |
| 2026-12-10 | 0.13-draft | Artifact 改為若干**成品部件**（`part`）的組合，四種（檢索索引、表格、檔案目錄、關係圖）是部件的型別。被取代的條文標「已由 D178 取代」並寫現行規則，條號不變：第 2 節「提案中」註記（容器 type 改為部件型別；保留鍵 `part`、`refs`，`core/chunk@0`、`core/row@0` 的選填 `key`）；第 6 節的範例（版本含 `parts`，逐部件記型別、位置、composer、`cfg`）、第 3 點、「提案中」與「實作現況」註記，新增第 5 點（部件間引用在發佈時檢查）；7.1 envelope 的 `artifact` 加 `part`、`content` 依部件型別；7.3 第 2、5、6 點與「提案中」「實作現況」註記（請求指定部件、`follow`、取用紀錄記部件名與型別）；第 9 節加一句（`artifact.part` 屬 additive）。狀態分三種：方向與 D178 第 (1)–(4) 點為已確認、未實作；依 Q5–Q19 寫出的細節為提案，待需求方確認；其餘條文的既有狀態不變。實作現況：程式仍是一個 artifact 一個檢索索引 | D178（已確認：方向與第 (1)–(4) 點）；`docs/archive/composite-artifact-impact.md` 第 2 節（草案）與第 5 節 Q5–Q19（待確認）；`openspec/changes/define-artifact-formats`、`access-four-formats`、`record-access-usage`（提案） |
| 2026-12-09 | 0.12-draft | 平台不再處理機密等級，存取只靠 grant。以等級為前提的條文標「已由 D177 取代」並寫現行規則，條號不變：第 1 節範例、1.1 第 5 點、1.4 第 2–5 點與 D158 的提案註記、5.2 `ctx.model.call`、第 7 節開頭、7.1 `classification`、7.3 第 4、6 點、8 節的對照表、8.4 第 1、6 項、10.1 處理規則一列。`classification` 欄位暫定保留為資料負責人自填的標籤，平台不解讀（D177 的解讀，待需求方確認；另一選項是整個移除）；實作現況：程式仍計算，待後續移除或改為純標籤 | D177（規劃者的解讀，待確認；`design-notes.html` 第 12 節「D177 的解讀」） |
| 2026-12-09 | 0.11-draft | 開頭（範圍、語言）；第 8 節整節標為不在範圍，新增 8.4「移交給消費端的義務」；1.4 第 1 點（agent memory）；7.2、7.3 的 agent 相關敘述；第 9 節 agent 列；第 11 節測試 1、4、7、8；第 10 節中涉及第 8 節的列加註 | D173 |
| 2026-12-09 | 0.11-draft | 7.3 第 6 點：寫入 audit 改為寫入取用紀錄，列出欄位、不記內容、寫不進去即失敗 | D174、D175 (1)–(5) |
| 2026-12-09 | 0.11-draft | 5.2「Plugin 不得／可」兩段與末段的隔離行程；10.2 第 11 項、10.5 第 5 項標為已取代 | D176、D160 |
| 2026-12-09 | 0.11-draft | 加註已確認決策對既有條文的影響，條文本身未改寫：1.5 第 3 點、5.1、5.2（服務型 plugin 不經 gateway）；1.6 第 2 點（artifact 撤回依發佈時的 lineage）；第 7 節開頭（access layer 內仍成立的保證） | D156、D157、D163、D173 |
| 2026-12-09 | 0.11-draft | 加「提案中」註記：1.4 第 5 點、1.5 第 3 點、1.6 第 2 點、第 2 節、5.2、5.4、第 6 節、7.1、7.3 | 未確認的 D158、D159、D161、D167–D172、D175 (6)；見各註記 |
| 2026-12-09 | 0.11-draft | 加「實作現況」註記：1.1、1.3、1.4、1.5、1.6、第 2 節、3.2–3.5、第 4 節、5.2–5.4、第 6 節、7.1–7.3 | 對照程式；`docs/data-model/data-model.md` 第 13 節、`docs/testing/testing-strategy.md` |
| 2026-12-09 | 0.11-draft | 標題由「三個介面」改為「兩個介面」（plugin 介面與 access layer 介面；agent template 介面已隨第 8 節移除）；第 8 節實作現況改為需求方的決定（既有 agent 程式先保留不動） | D173；需求方 2026-12-09 回覆「都沒問題」 |
| 2026-12-09 | 0.11-draft | Type 的版本格式統一為 `@<major>`：第 2 節第 1 點原為 `@<major>.<minor>`、第 1 節範例原為 `core/unit.fact@0.1`，與第 2 節的表、程式與所有 manifest（只用 `@0`、`@1`）不一致，以表與程式為準。同一個 major 內只允許 additive 變更（第 4 點），相容的變更不需要在 type 上區分，所以不需要 minor | `docs/data-model/data-model.md` 第 13 節第 1 點 |
| 2026-12-09 | 0.11-draft | 7.3 第 6 點加「本版範圍」：這一版與其他 schema 同一個資料庫帳號；1.6、第 6 節、7.1–7.3 補「實作現況」（架構審查發現的實作落差） | `record-access-usage` design 3、Risks；`design-notes.html` 第 12 節「架構審查（2026-12-09）」 |

**本文哪些部分難以回頭**：第 1、2、3 節（契約、id、不變量）、第 5.2 節（context 的 handle 清單）、第 7.1 節（envelope 欄位）。這幾處請優先審。

---

## 1. 共用契約

Pipeline 每一層的每一筆輸出都是一筆 **record**，結構相同 [D21, D24]。框架只解讀下列欄位，不解讀 `payload`。

```jsonc
{
  "id":      "v_7f3a…/n-9c21e0aa…",       // 1.1
  "type":    "core/unit.fact@0",           // 第 2 節
  "payload": { /* 依 type 的 schema */ },
  "lineage": {
    "support": [                           // plugin 宣告：本筆內容的依據
      { "id": "…", "rev": 3, "locator": { /* 1.3，僅指向來源時必填 */ } }
    ],
    "inputs_fp": "…",                      // 框架記錄：實際交給 plugin 的輸入 id 清單的雜湊 [D38, D87]
                                           // 清單存在 project 的 input_sets 表，一次執行一份。2026-12-18 之前的 record 直接帶 "inputs": [...] [D195]
    "locators": [                          // 框架記錄：沿 support 走到來源版本所得的位置 [D135]
      { "source": "v_7f3a…", "page": 12, "region": [ … ] }
    ]
  },
  "acl": {
    "project":        "dp_fab12_yield",    // 所屬資料管理 project，終身不變 [D20]
    "classification": "B"                  // 已由 D177 取代：平台不解讀，見 1.4
  },
  "version": {
    "rev":         3,                      // 1.5
    "at":          "2026-12-06T09:30:00+08:00",
    "producer":    { "plugin": "core.densify.basic", "plugin_version": "0.3.1", "model": "glm-5.3-flash@2026-10" },
    "fingerprint": "sha256:…"              // 1.2
  },
  "state": "active"                        // active | stale | tombstoned，見 1.6
}
```

### 1.1 id

1. id 由**框架**配發，plugin 不得自行指定 [D87]。
2. 格式為 `<scope>/<層代號>-<雜湊前 32 碼>`（128 位元）[D274]。`scope` 是產生這筆 record 的處理單位的 id（第 5.4 節）。層代號：`s` 來源版本、`n` 節點、`u` 單元、`r` 關係、`k` 知識、`a` artifact 項目。
3. 雜湊對 plugin 的**原始輸出**計算：`sha256(type ‖ canonical(payload) ‖ sorted(support.id))` [D36]。`canonical` 為 RFC 8785 JSON 正規化。
4. 同一個 scope 內雜湊相同時，依原始輸出的出現順序加序號：`….2`。這是 id 中唯一與順序有關的部分，只在內容完全相同時出現。「內容相同」指 `type`、`payload`、排序後的 support id 三者都相同。內容不同而 id 相同時，框架 MUST 讓整個處理單位失敗，記 error `record_id_collision`。框架不得把新內容寫成舊紀錄的 rev，也不得留下舊內容而不報錯 [D274]。
5. id 一經配發，終身不變、不重用 [D36]。D274 之前配發的 id 只有雜湊前 8 碼，仍然有效。重跑得到相同的內容時沿用 8 碼 id。8 碼的紀錄內容不同時，新紀錄用 32 碼 id，舊紀錄不改寫。人工修正、裁決<s>、重新計算 classification</s>都不改變 id。（「重新計算 classification」已由 D177 取代：平台不再計算。）
6. 來源版本的 id（`v_…`）由框架在 Acquire 時產生，與檔案雜湊、與歸屬哪個 logical document 都無關 [3.6]。
7. 跨層引用必須使用完整 id。被引用的 id 不在有效輸入中時，引用方必須回報**懸空引用**，不得改指其他 record [D36]。唯一例外是框架依「舊 id → 新 id」對應表所做的確定性改寫，且只適用於已失效的舊 id。

> **實作現況**：第 3 點的 `canonical` 是近似 RFC 8785 的 `json.dumps(sort_keys=True)`，payload 含浮點數時數字格式可能與 JCS 不同（`pipeline.canonical` 的註記）。第 4 點的內容比較用 `pipeline._content`：數字比十進位值，所以 PostgreSQL `jsonb` 改寫數字的寫法時不會誤判。它只和已提交的紀錄比，同一輪平行執行的兩個 plugin 彼此不比。第 6 點：來源版本 id 為 `v_` 加 12 碼隨機十六進位（`pipeline.upload`）。第 7 點的「舊 id → 新 id」對應表沒有實作；support 指到不在輸入中的 id 時，依 3.1 移除並記 warning `support_not_in_inputs`。

### 1.2 指紋（fingerprint）

指紋用來回答「這筆 record 和審核過的那一筆是不是同一件事」[D41]。

1. 指紋 = `sha256(canonical(原始 payload) ‖ 各 support 所指 record 的指紋 ‖ type)`。指向來源版本（`core/source`）的 support **不計入**：檔案任何一處改動都會改變整份檔案的雜湊，計入會使新版本中未變動的內容全部對不回。
2. 指紋不得包含位置資訊（頁碼、順序、列號）。在文件開頭插入一段，不應使後面的審核失效。因此 payload 不得含位置：位置只寫在指向來源版本的 `support` 的 locator [D135]。
3. 指紋對原始輸出計算。人工修正不改變指紋，所以修正在重跑後仍可對回。
4. **輸入指紋**指一筆 record 的 `inputs` 所指各 record 的指紋集合的雜湊，用於第 3.4 節的穩定性規則。它可由契約推導，不另存欄位。

### 1.3 locator

`support` 指向來源版本（層代號 `s`）時，`locator` 必填 [D24]。

```jsonc
{ "page": 12,                          // 必填：容器（頁、投影片、工作表）的序號，從 1 起算；沒有容器的檔案為 1
  "kind": "slide",                     // 選填：容器的種類 page | slide | sheet | document，未填視為 page
  "region": [0.12, 0.30, 0.55, 0.48],  // 選填：版面固定的容器內，正規化到 0–1 的 x0,y0,x1,y1
  "range": "B2:D9",                    // 選填：格狀容器內的儲存格範圍
  "order": 17,                         // 選填：容器內的閱讀順序
  "anchor": "shape:17",                // 選填：格式原生的定位，plugin 自訂，框架不解讀
  "label": "第 120 行起",              // 選填：頁層級、給人看的位置說明。同一頁的 locator 都相同。有它時出處顯示它，不顯示 page
  "grid": {"xs": [...], "ys": [...]},  // 選填：表格的格線位置（正規化），各比欄數、列數多一；看不到的列不列出 [D140]
  "line": [0.62, 0.66, 0.43, 0.78] }   // 選填：線條的起點與終點（正規化）；有箭頭時終點是箭頭所指的一端 [D140]
```

精度要求：至少到容器；能定位到區塊時應提供 `region` 或 `range`。位置回答兩件事：在哪個容器、在容器裡的哪裡 [D131]。章節這類邏輯階層不是容器，以 Extract 的關係（`core/node.structure` 的 `section`）表達。

**`lineage.locators`** [D135]：框架在提交時為每筆 record 記錄，內容是沿 `support` 走到來源版本所得的 locator，各帶來源版本的 id（`source`）。同一來源、同一容器有多個不同區域時只留到容器（保留 `kind` 與 `label`）。它與 `inputs` 一樣是框架記錄的欄位，不計入 id 與指紋。衍生的 record（OCR、圖片描述、下游各階段）因此不需要在 payload 重複位置。

**`within`** [D139]：指向上游 record 的 `support` 可以帶 `within`，把位置縮小到上游 record 的一部分，例如表格的一列：`{"id": "…/n-3f2a", "rev": 1, "within": {"range": "A17:J17", "region": [0.02, 0.61, 0.98, 0.64]}}`。框架算 `lineage.locators` 時以 `within` 的 `region`、`range` 取代上游的值，並去掉 `grid`。`within` 只能縮小，不得指到上游 record 的範圍之外；它和 locator 一樣不計入 id 與指紋。

> **實作現況**：框架不檢查 `within` 是否落在上游 record 的範圍內，直接以它取代上游的位置（`pipeline._locators` 的註記）。

### 1.4 acl

1. `project` 為 record 所屬的資料管理 project。每筆 record 恰屬一個 project，終身不變 [D20]。資料端的儲存（來源副本、衍生資料、serving store）以資料管理 project 為分隔單位，不同 project 的 record 不得共存於同一個儲存位置；取用方的儲存（agent memory、agent 呼叫的 gateway 紀錄）以調取 project 為分隔單位 [D106]。（2026-12-09 依 D173：agent memory 與 agent 的 model 呼叫已不在本平台範圍，「取用方的儲存」這半句改列為移交給取用方的義務，見 8.4。）
2. ~~`classification` 由**框架**計算：取 `lineage.inputs` 所指各 record 的 classification 最高者。Plugin 不得設定。~~ **已由 D177 取代（2026-12-09）**：平台不處理機密等級，誰能取用只由 grant 決定（7.2、7.3）。`acl` 中用於存取的只有 `project`。`classification` 暫定保留為 pipeline 提供者自填的標籤，平台不解讀（D177 的解讀，待需求方確認；另一選項是整個移除）：框架不計算、不傳播，plugin 也不得設定。
3. ~~來源版本的 classification 在 Acquire 時由人標註，必填、無預設值 [D80]。~~ **已由 D177 取代**：若保留為標籤，由 pipeline 提供者在 Acquire 時填寫；是否必填隨欄位存廢一起待確認。
4. ~~Classification 只能經來源重新標註而改變。上調立即沿 `inputs` 向下游傳播；下調須走簽核。~~ **已由 D177 取代**：沒有上調傳播與下調簽核。收緊只有撤回（1.6）與 grant 撤銷（7.3 第 4 點）。
5. ~~**Handling rules 的內容暫不定義** [D101]。Classification 照常標註、計算、傳播、隨輸出帶出，但目前沒有任何規則依它限制流向；誰可取用完全由 project 與 grant 決定。Gateway 與 access layer 保留檢查點，規則表為空即全部放行。~~ **已由 D177 取代**：沒有 handling rules，gateway 與 access layer 不保留依等級的檢查點；誰可取用只由 project 與 grant 決定。內容可送往哪些服務型 plugin 或 model 由誰把關，待決（`design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」）。

> ~~**提案中**：服務型 plugin 註冊時標明可收的最高機密等級，處理單位的輸入（含 `prev`）高於它時不送出（D158），即依 classification 限制流向；見 `openspec/changes/host-plugin-services`，未實作。~~ **已由 D177 取代**：等級上限已從 `host-plugin-services` 移除；D158 仍提案中的部分只剩「預設只對註冊它的 project 啟用、其他 project 明確啟用」。
>
> **實作現況（D177）**：程式仍計算並儲存 classification（第 2 點的舊規則：`pipeline._execute` 取全部 `inputs` 的最高者；Acquire 時必填），access layer 也照樣回傳；待後續移除或改為純標籤，這一版沒有改程式。
>
> **實作現況**：第 1 點：每個資料管理 project 一個 PostgreSQL schema `dp_<key>` 與一個 MinIO bucket `dp-<key>`（`storage.create_project`），gateway 的呼叫快取也在 `dp_<key>.call_cache`；但 gateway 的呼叫紀錄 `control.gateway_log` 是全平台一張表，資料管理 project 與調取 project 的呼叫都寫在裡面（只記 project、model、cached，不記內容，見 5.2）。第 2 點（舊規則）：取全部 `inputs` 的最高者（`pipeline._execute`）。第 4 點：重新標註、上調的傳播與下調的簽核都沒有實作（程式中沒有對應的函式），D177 之後也不再需要。第 5 點：gateway 與 access layer 都沒有檢查點的程式，與 D177 之後的規則一致。

### 1.5 version

1. 同一個 id 的 `payload` 永不改變。唯一例外是 1.6 的安全性撤回清除。
2. `rev` 為從 1 起算的整數。同一個 id 的 `lineage`、`acl`、`producer` 任一改變時，框架寫入新的 rev；舊 rev 保留、不可變 [D78]。
3. `producer.model` 在 plugin 有呼叫 model 或 OCR 時必填，值由 gateway 回報，plugin 不得自填 [D69]。`producer.cfg` 為產生這筆 record 時生效設定的雜湊，由框架填寫 [D122]。
4. `at` 為框架寫入該 rev 的時間。

> **第 3 點與服務型 plugin**：D156、D157 已確認：服務型 plugin 內部的 model 與 OCR 呼叫不經平台 gateway，平台看不到；`producer.model` 對它們無法由 gateway 回報。**提案中**：由服務回報用過的 model、平台不核對（D161 第（3）項）；見 `openspec/changes/host-plugin-services`，未實作。第 3 點對內建 plugin 照舊成立（D160）。
>
> **實作現況**：第 3 點：一個單位用過多個 model 或引擎時，`producer.model` 只記最後一個（`models[-1]`）；`ctx.model.call` 記的是 gateway 回報的名稱，`ctx.ocr.*` 記的是 plugin 傳入的引擎名稱（gateway 不回報）。來源版本（`core/source`）的 `producer` 為 `core.acquire.upload`、版本 `"0"`，沒有 `cfg`。

### 1.6 state

| 值 | 意義 | 對外 |
|---|---|---|
| `active` | 有效 | 可見 |
| `stale` | 來源已過期或被取代 | 可見，帶標記 |
| `tombstoned` | 已撤回 | 不可見。安全性撤回時 `payload` 必須清除，只留 id 與 lineage |

1. 轉移只能由框架執行。`tombstoned` 為終態。
2. 來源被撤回時，沿 `inputs` 向下游傳播 [D23]。
3. 審核結果**不在** `state` 中，見第 4 節 [D41]。

> **與第 2 點的關係**：D163（已確認）規定已發佈的 artifact 在查詢時以每筆資料發佈時記下的 lineage（`lineage_ids`）排除已撤回的資料，而不是沿 `inputs` 傳播：處理單位為 `project` 的 Compose，`inputs` 是整個 project，沿它傳播會使撤回一份文件就撤回整個 artifact。容器與欄位的定義**提案中**，見 `openspec/changes/define-artifact-formats`，未實作。第 2 點對 pipeline 內的 record 是否同樣改寫，D163 沒有說，未確認。
>
> **實作現況**：程式寫入 `active`，以及來源版本的 `stale`（D250，提案，2026-12-27）。上傳時給了 `supersedes`，新版的 document 層處理成功、而且沒有 error 級的 check 後，框架替舊版的來源寫入一個 `state: stale` 的新 rev。有 error 或選用的 plugin 失敗時，人可以用 `pipeline.accept` 接受這個新版，框架立刻做同樣的寫入。在那之前舊版有效，新版不進 project 層。舊版的衍生 record 不改 `state`，project 層讀取時依來源的 `state` 過濾。人用 `pipeline.remove` 移除一份來源時，框架也寫入 `state: stale` 的新 rev（D254）。它只停用，不清除 payload，所以不是 `tombstoned`。要發佈的內容仍指到 `stale` 的來源時，發佈整次拒絕。沒有 `tombstoned` 的轉移：撤回（driver 的 `withdraw`）標為 M3、未實作。另外 `pipeline.upload` 先把檔案寫進 MinIO 再提交 record，提交失敗時留下沒有 record 指向的物件，安全性撤回找不到它（`design-notes.html` 第 12 節「架構審查（2026-12-09）」第 5、15 項）。
>
> **提案**（D250、D251）：`stale` 不回到 `active`。還原舊版時，框架把舊版的副本當成新的來源版本上傳，它取代最後上傳的那一版。還原已移除的來源也用這個做法（D254）。一個來源版本最多被一個新版取代（D252）。
>
> **未定義**（設計缺口，不是實作落差）：`stale` 能不能轉到 `tombstoned` 本節沒有規定，只規定 `tombstoned` 為終態；見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」第 15 項。

---

## 2. Type registry

1. `type` 的格式為 `<namespace>/<name>@<major>`（2026-12-09 統一，原文為 `@<major>.<minor>`，見修訂紀錄）。`core/` 保留給平台。其他 namespace 屬於註冊它的 plugin 開發者 [D33]。
2. 每個 type 註冊時必須提供：所屬階段、payload 的 JSON Schema、穩定度（`stable` / `beta` / `alpha`）、負責人。
3. 框架視 payload 為 opaque，只做 schema 驗證與依 type 分派。Extract 共用 type 的 schema 隨 SDK 提供（`kmp.types`）；框架在提交前驗證，不符的 record 記 error、不提交。非 `core/` 的 type 在 type registry 實作前不驗證。
3a. **階段內部 type** [D130]：只有某種格式才有的結構使用該格式自己的 namespace（例如 `pptx/connector`），並在 manifest 的 `internal_types` 宣告。框架不把它交給其他階段；其他階段的 plugin 宣告要讀它時，安裝即被拒絕。
4. 同一個 major 內只允許 additive 變更。Breaking change 必須升 major，並附 migration [D84, D85]。
5. Skeleton 提供的 core type：

| type | 階段 | 穩定度 | 說明 |
|---|---|---|---|
| `core/source@1` | Acquire | stable | 來源版本：副本位置、來源 metadata、與前一版的關係（取代 / 延續）[D82] |
| `core/node.*@0` | Extract | alpha | 跨格式共用的輸出，見下表 [D130] |
| `core/unit.*@0` | Densify | alpha | Self-contained 的單元：`core/unit.page`（一頁一筆）、`core/unit.fact`（原子事實，見下）[D139] |
| `core/relation@1` | Cluster | stable | `kind` 只能是 `same`、`related`、`conflict`、`supersede` [D34]。群組的形狀見下 [D199] |
| `core/knowledge.*@0` | Synthesize | alpha | 一則知識。目前只有 `core/knowledge.insight@0`，見下 [D203] |
| `core/chunk@0` | Compose | alpha | Chunk set composer 的輸出項目 |

> **提案中**：四種 artifact 格式的容器 type `core/row@0`、`core/file@0`、`core/graph.node@0`、`core/graph.edge@0`（D164 已確認以 record type 寫入；type 的細節依 D167，待確認）；見 `openspec/changes/define-artifact-formats`，未實作。
>
> **已由 D178 取代（2026-12-10）**：上段的「artifact 格式」。現行規則（已確認、未實作）：四種是**成品部件**（`part`）的型別（`retrieval`、`rdb`、`files`、`graph`），一個 artifact 由若干部件組成，同一型別可有多個部件、各有名稱；上列 type 是各型別的紀錄類型，`core/chunk@0` 屬 `retrieval`。以下為**提案，待需求方確認**（D178 的待確認點 Q6、Q8）：payload 最上層的 `part`（字串，對到宣告了同一標籤的部件）與 `refs`（`[{"part": <部件名>, "key": <鍵>}…]`，部件間引用，`core/graph.edge@0` 不帶）是平台保留鍵；`core/chunk@0` 與 `core/row@0` 加選填的 `key`（被引用時的鍵）。保留這三個鍵會改變「`core/chunk@0` 中 `text` 以外的鍵自訂」的範圍；目前唯一的輸出 `{text, unit}` 不受影響。見 `openspec/changes/define-artifact-formats`。
>
> **實作現況**：第 1 點：程式與所有 manifest 只用 major（`@0`、`@1`），與本文一致（原本的 `@<major>.<minor>` 與範例 `core/unit.fact@0.1` 已於 2026-12-09 統一為 `@<major>`）。第 2 點：type registry 沒有實作，沒有註冊、穩定度、負責人的紀錄。第 3 點：`kmp.types.SCHEMAS` 沒有 `core/source@1`、`core/unit.page@0`、`core/chunk@0` 的 schema，框架不驗證這三種；`core/relation@1`、`core/knowledge.insight@0` 有 schema，由 `core.cluster.topics`、`core.synthesize.topics` 產出（2026-12-18）。本表 `core/source@1` 的「與前一版的關係（取代／延續）」：payload 只有 `supersedes`，沒有「延續」。第 3a 點：已實作（`pipeline._check_internal`、`_inputs`）。

6. Extract 的共用 type [D130–D136]。每筆 payload 帶 `origin`（`native` 直接取自來源檔案、`ocr`、`model`、`program` 由程式從其他 node 推導）；作者保留但不在畫面上的內容另帶 `visibility: retained` 與 `retained_as`（`hidden_container`、`notes`、`comment`、`revision`、`hidden_range`）。每頁重複的範本內容帶選填的 `template`（`master`、`layout`、`placeholder`）；一份文件只有一筆，support 列出每個看得到它的容器 [D154]。

| type | 意義 | payload 的重點 |
|---|---|---|
| `core/node.text` | 一段文字 | `text`、`role`（`title`、`heading`、`body`、`list_item`、`caption`、`footnote`、`header`、`footer`、`note`、`comment`）、`level`、`spans`（有意義的格式 [D134]） |
| `core/node.table` | 一張表（原生表格、嵌入的活頁簿、由表格辨識引擎從圖片還原的表格 [D143]）| `rows`、`cols`、`header_rows`、`cells`（合併區只在起點格出現；`fill` 是讀者看到的底色，只記與表格配色不同的格；`formula`）、`text`（每列帶表頭的可讀文字） |
| `core/node.picture` | 一張圖，讀者看到的樣子 | `asset`、`media_type`、`alt`、`cell` |
| `core/node.chart` | 原生圖表的資料 | `kind`、`title`、`axes`、`series`、`text` |
| `core/node.container` | 頁、投影片、工作表 | `kind`、`title`、`name`、`width`、`height` |
| `core/node.page_image` | 容器轉成的影像 | `asset`、`width`、`height` |
| `core/node.ocr` | 影像上辨識出的文字 | `target`、`lines`、`text` |
| `core/node.figure_type` | 圖片的類型 | `target`、`figure_type` |
| `core/node.figure` | 影像的描述 | `target`、`text`、`figure_type`、`unsupported`（選填，字串清單：描述裡在這張圖片的 OCR 中找不到依據、也沒有標成估計值的數值與代碼；同時記 warning `figure_number_unsupported`，target 為圖片，detail 列出數值 [D150]） |
| `core/node.structure` | 元素之間的關係 | `kind`（`flow`、`group`、`contain`、`cell`、`caption_of`、`emphasis`、`order`、`section`、`mark`）、`members`、`edges`、`note`；`mark` 另帶 `mark`（`check`、`cross`、`circle`、`frame`、`underline`、`arrow`、`highlight`、`other`）、`target_text`、`cell`、`checked`、`unchecked` [D140]，燈號與底色另帶 `color`、`shape`、`like` [D290]；`emphasis` 可帶意義 [D145]：`meaning`、`signal`（標示的方式，由程式寫）、`basis`（`legend` 頁面上有說明；`context` 由上下文推得）、`evidence`（說明的原文）、`cells`、`target_text`。帶 `meaning` 時 `basis` 必填，`basis` 為 `legend` 時 `evidence` 必填，由框架依 schema 驗證 |

---

**`core/unit.fact@0`** [D139]：一句可以單獨閱讀、只講一件事的陳述。payload 為 `{text, topic, origin}`：`topic` 是它所屬的主題（通常是頁標題）；`origin` 為 `model`（由 model 改寫，程式核對過引用與數字）或 `program`（由程式從表格逐列產生）。依據的 node 是作者保留、但不在畫面上的內容時，沿用 `visibility: retained` 與 `retained_as`。位置不寫在 payload，由 `support` 得出，因此精確到它依據的元素或表格的一列。payload schema 在 `kmp.types`，框架在提交前驗證。

**`core/relation@1`** [D144, D199, D200]：payload 為 `{origin, kind, members, label, note}`。`members` 是單元的 id，`related` 至少一個，其他三種至少兩個 [D258]。`support` 即成員。分群用 `kind: related`，一群一筆，`label` 是主題名稱，在 project 內唯一，也是群的鍵。`note` 一句說明範圍，只給 Cluster 用，不發佈 [D260]。一個單元至多屬於一群。內建的 `core.cluster.topics` 讓每個單元都在一個群裡：一般的群至少兩個成員，其餘的單元放進「其他內容」，這個群可以只有一個成員 [D258]。`origin` 為 `model`（這次執行問過 model）或 `program`（沿用上一次的群）。`same`、`conflict`、`supersede` 之後用同一個形狀（至少兩個成員、不需要 `label`）。

**`core/knowledge.insight@0`** [D203]：一句知識。payload 為 `{origin, kind, statement, topic, note}`。`kind` 是 `summary`（一群最多一筆）、`point`、`conflict`（不同出處互相矛盾，或同一頁裡程式確認互相矛盾 [D273]，只標出、不判斷誰對）。`topic` 是所屬群的 `label`。`note` 選填。`support` 只放引用的單元，所以位置只到引用的頁。

## 3. 框架層不變量

框架在 plugin 回傳後、提交前檢查。這三條與方法無關 [D35]。

### 3.1 出處

除來源版本外，每筆 record 的 `support` 不得為空，且所指的 id 必須存在於本次的輸入中。違反時框架移除不合法的引用並記 warning；移除後 `support` 為空者為 error。

### 3.2 交代

每個輸入 record 必須被至少一筆輸出的 `support` 引用，或出現在 plugin 回傳的捨棄清單中並附理由（第 5.3 節的 `dropped`）。檢查以**實際交給 plugin 的內容**為準。

Cluster 例外：它的輸出是關係，一個單元沒有與任何單元產生關係是正常結果，不需列入捨棄清單。單元本身原樣傳往 Synthesize。

> **實作現況**：未交代的輸入記 warning `input_unaccounted`，Cluster 除外（`pipeline._execute`）。捨棄清單只用來判斷是否已交代，`reason` 不儲存，事後查不到捨棄的理由。

### 3.3 內容

輸出 `payload` 中的數字，必須出現在它的 `support` 所指的輸入中。比對前正規化千分位、全形半形、量詞。違反時記 warning，record 保留。

Extract 例外：它的輸入是來源檔案的位元組，沒有可比對的文字。Extract 的正確性由 conformance test 的抽樣比對負責 [3.2 各階段規格]。

> **實作現況**：框架沒有實作這條檢查（`pipeline._execute` 的註記延到 M3）。部分 plugin 自行核對數字，例如 `core.densify.facts`、`core.extract.figure`（D150），那是 plugin 的行為，不是框架的不變量。

### 3.4 已審核單位的穩定性

重跑時，輸入指紋未變的已審核 record 必須原樣保留 [D36]。Plugin 可對它提出更新提議（第 5.3 節的 `proposals`），核准前舊 record 維持有效。

> **實作現況**：重跑不改變人的決定，因為決定存在另一張表（第 4 節）。指紋改變而對不上的決定要由人確認，確認前不能發佈。框架只在重跑得到同一個 id、且 `lineage`、`acl`、`producer` 都相同時沿用舊 record；`proposals` 不讀也不存。

### 3.5 檢查結果

| 級別 | 處理 |
|---|---|
| error | 該筆 record 移除，或整個處理單位標為失敗 |
| warning | Record 保留，審核狀態為 `flagged` [D43] |
| info | 只記錄。不改變 record 的審核狀態，也不改變處理單位的執行狀態 [D137]。用於照規則處理的正常結果，例如 Extract 排除了讀者看不到的內容 |

未通過時，框架附上問題讓 plugin 重試一次，以重試結果為準。

各階段自己的 invariant（例如 Densify 的 self-contained）不由框架檢查，而是 conformance test 的准入標準 [D31, D35]。

> **實作現況**：error 時該筆不提交，plugin 丟出例外時整個單位記為失敗；檢查結果存在 `dp_<key>.runs.checks`。warning 不會使 record 成為 `flagged`：沒有審核疊加層，發佈時每筆一律標 `auto-passed`（`artifact.publish`）。「未通過時附上問題讓 plugin 重試一次」沒有實作（`pipeline._execute` 的註記）；部分 plugin 自己重問一次（`docs/testing/testing-strategy.md` 第 6 節第 1 點）。

---

## 4. 審核疊加層

審核介面不在 A1 範圍，但 reviewed view 是 plugin 的輸入，所以紀錄的形狀在此固定 [D41]。

```jsonc
{ "target_id": "…", "fingerprint": "sha256:…",
  "action": "approve | reject | correct | adjudicate",
  "value": { /* correct、adjudicate 時為修正後的 payload 或裁決值 */ },
  "reason": "…", "reviewer": "<principal>", "at": "<時間>" }
```

1. 審核紀錄 append-only，不改動 record。
2. `reviewed view = record ⊕ overlay`。下游一律讀 reviewed view。
3. 重跑後指紋相同且候選唯一時，紀錄自動沿用到新 id；否則交人確認。
4. Reviewed view 中每筆 record 帶審核狀態：`human-reviewed`、`auto-passed`、`flagged` [D43]。審核狀態放在 reviewed view 的 record 最上層的 `review` 鍵；它屬於 view，不屬於 record 本身，不計入指紋 [D111]。

> **實作現況**（D288，2026-12-30）：已實作在 `kmp_platform.review`。
>
> - **儲存**：每個資料管理 project 一張只新增的 `reviews` 表。第一次提交決定時才建表。同一個目標以最後一筆為準。
> - **動作**：`approve` 用原始內容，也用來收回之前的決定。`reject` 不交給下游。`correct` 把 payload 換成 `value`。`adjudicate` 還沒有實作，提交時拒絕。
> - **合併**：框架在讀取 plugin 的 `inputs` 與 `prev` 時合併。原始 record 不變。合併後的 record 沒有 `review` 鍵，`rev` 不變，`fingerprint` 依修改後的內容重算。所以既有的 plugin 不用改，下游會自動重跑。
> - **可以修改的 record**：Extract 的全部 record、`core/unit.fact`、`core/relation`、`core/knowledge.*`。其他 record 由它們產生，提交時拒絕並列出要改哪些。
> - **補上漏讀的內容**：存成一筆普通的 Extract record，`producer.plugin` 是 `human`。撤掉時對它提交 `reject`。
> - **第 3 點**：比對的是 type、payload 與依據的原始內容。payload 裡其他 record 的 id 換成那筆 record 自己的比對值，所以不受來源版本影響。沿用 `value` 時，裡面的 id 換成新版的 id。沿用在讀取時計算，不寫入。`correct` 的值和原始內容相同時，效果等於 `approve`。對不上的 `correct`、`reject` 與補上的內容要由人確認，確認前不能發佈。對不上的 `approve` 不擋發佈。
> - **第 4 點**：狀態只寫在發佈的項目。有人對 record 本身做過決定時算看過。record 的 `version.producer` 沒有 `model`，而且 `support` 的 record 都看過時，也算看過。有 `model` 的 record 不由上游繼承（D291）。項目看過時是 `human-reviewed`，否則是 `auto-passed`。`flagged` 還沒有使用。
> - **發佈**：人的決定還沒有用在成品時，框架拒絕發佈。
> - **審核政策**（D291）：每個資料管理 project 一個值，`none`（預設）或 `all`。做法見第 6 節第 2 點的實作現況。

---

## 5. Pipeline plugin 介面

Acquire 的 connector、各階段的 plugin、composer 共用同一個介面 [D86]。

### 5.1 註冊（manifest）

```yaml
name: core.densify.basic
version: 0.3.1
stage: densify                 # acquire | extract | densify | cluster | synthesize | compose
input_types:  ["core/node.*@0"]
output_types: ["core/unit.fact@0", "core/unit.table@0"]
internal_types: []             # 選填。output_types 的子集：階段內部 type，其他階段讀不到 [D130]
deterministic: false           # true 時框架可依輸入指紋快取
models: ["glm-5.3-flash"]      # 需要呼叫的 model 與 OCR 引擎；未列出者 gateway 拒絕
unit_of_work: document         # 第 5.4 節
config_schema: { … }           # cfg 的 JSON Schema
optional: false                # 選填。true 才能由 project 的設定關閉 [D122]
prompt_variables: [context]    # 選填。設定中名為 prompt 的樣板可用的變數；用到其他變數的設定會被拒絕
before: []                     # 選填。同階段、互相讀對方輸出的 plugin：列在這裡的排在自己之後 [D145]
check_notes: {}                # 選填，Cluster 用。check 代碼 → 一句固定的說明，處理報告會寫出來並發佈 [D258]
formats: ["pdf"]               # 選填。副檔名清單（小寫、不含點）。document 單位：只有 core/source 的檔名副檔名在清單內的文件才交給這個 plugin，其他文件視為沒有輸入 [D153]。project 單位：只過濾 core/source，不影響其他 type [D295]。沒寫就不過濾
```

Plugin 以一個 Python 套件交付：目錄內含 `manifest.yaml`，並由 `__init__.py` 匯出第 5.2 節的 `run` [D111]。

> **服務型 plugin**：D156 已確認：非平台團隊的 plugin 由各 data project 負責人以平台的範本啟動成服務、註冊到平台，由平台呼叫與監控；作者寫的仍是本節的套件與 5.2 的 `run`。內建 plugin 留在平台行程內執行（D160、D176）。範本、協定、註冊與啟用**提案中**，見 `openspec/changes/host-plugin-services`（D158、D161），未實作。

框架依 `(stage, input_types)` 分派。無 plugin 認領的 type 在 Cluster 與 Synthesize 一律 pass-through [D33]。

> **實作現況**（2026-12-18，D198）：`pipeline._inputs` 往前找上游時，Cluster 與 Synthesize 的輸出疊在單元之上：讀到這兩個階段之後繼續往前，直到一個有 plugin 的其他階段。所以 Synthesize 讀得到 relation 與單元，Compose 讀得到 relation、知識與單元。單元不論是否被認領都原樣通過。兩個階段都沒有 plugin 時，走法與先前逐筆相同。

**直接讀來源** [D295]：`input_types` 明確列出 `core/source@1` 的 plugin，不論在哪個階段、中間的階段裝了什麼，都讀得到現行的來源版本。以萬用字元相符的不算。已停用的來源與等待取代舊版的新版照舊排除。沒有 document 層 plugin 處理、但有啟用的 project 層 plugin 直接讀的新版，立刻取代舊版。沒有任何 plugin 讀得到的新版不能取代舊版。

**同階段串接** [D118]：同一階段可安裝多個 plugin。甲的 `output_types` 與乙的 `input_types` 相符時，乙排在甲之後，乙的輸入除了上游階段的現行輸出，還包含甲的現行輸出。順序只由 type 推導，沒有另外的流程定義。相符關係不得在不同的 plugin 之間形成循環；違反者安裝時即被拒絕。Plugin 讀不到自己的輸出，所以 `input_types` 與自己的 `output_types` 相符不算循環 [D138]：它讀的是其他 plugin 產出的同一種 type。
兩個 plugin 互相讀對方輸出的 type 時（例如標示的裁決與整頁解讀都讀寫 `core/node.structure`），type 推導不出先後，由其中一方在 manifest 的 `before` 列出另一方 [D145]：甲列出乙，甲就排在乙之前，乙不算甲的上游；甲之後重跑時仍讀得到乙上一次的輸出。`before` 只能解開互讀，不能用來排列沒有 type 關係的 plugin（那些本來就沒有先後的需要）。

Plugin 套件可附 `defaults.yaml` 作為預設設定。資料管理 project 的設定只記錄它覆蓋的項目，`cfg` 是預設與覆蓋逐鍵合併的結果，並須通過 `config_schema` [D122]。

### 5.2 函式與 context

```python
def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult: ...
```

| 參數 | 內容 |
|---|---|
| `inputs` | 本處理單位的輸入，為 **reviewed view** |
| `prev` | 本處理單位上次執行的輸出（reviewed view）；首次為空。用於穩定性規則 |
| `cfg` | 此 plugin 生效的設定：套件的預設值加上資料管理 project 的覆蓋（5.1） |

Plugin 必須是**無副作用的函式**。所有對外動作只能經 `ctx` 的 handle：

| Handle | 用途 | 框架藉此做到 |
|---|---|---|
| `ctx.model.call(model, messages, …)` | 呼叫 LLM / VLM | 計量、audit；記錄送出的內容 [D69]。（原列的 handling rules 已由 D177 取代。）內容紀錄依呼叫方的 project 分開存放 [D107] |
| `ctx.ocr.read(engine, image, media_type)` | 對一張影像做 OCR，回傳文字行的清單：`text`、`bbox`（正規化到 0–1）、`confidence` | 與 `model.call` 同一套核准清單、計量與 audit；`engine` 須列在 manifest 的 `models` [D117] |
| `ctx.ocr.table(engine, image, media_type)` | 辨識影像中的表格，回傳表格的清單：`bbox`、`rows`、`cols`、`header_rows`、`grid`（有框線時）、`cells`（`row`、`col`、`rowspan`、`colspan`、`text`、`bbox`、`fill`）；位置正規化到 0–1 | 與 `ocr.read` 相同：核准清單、紀錄、依（引擎、影像內容）快取 [D143] |
| `ctx.ocr.document(engine, data, media_type)` | 解析一頁單頁 PDF，回傳 `{width, height, ocr, items[]}`；每個 item 有 `ref`、`label`、`bbox`（0–1，原點在左上）、`text`，必要時有 `visible`、`level`、`depth`、`marker`、表格欄位、`captions` | 與 `ocr.read`、`ocr.table` 相同：核准清單、紀錄、快取（快取鍵包含端點）[D153] |
| `ctx.blob.read(record_id)` | 讀取來源副本或 asset 的位元組 | 記入實際輸入集合 [D87] |
| `ctx.blob.put(bytes, media_type)` | 存放衍生的 asset（例如頁面影像），回傳可放進 payload 的參照 | 歸屬 project、隨 record 一起撤回 |
| `ctx.source.fetch(item)` | 僅 Acquire：經已註冊的來源連線取得項目 | 來源憑證不交給 plugin。Skeleton 為手動上傳，不提供此 handle |
| `ctx.map(fn, items)` | 同時處理多個項目（圖片、頁），結果依 `items` 的順序回傳 | 平行度與對外呼叫數由框架限制（`KMP_WORKERS`）；`producer.model` 依項目順序記錄，不受完成先後影響。`fn` 只回傳值、不得改動共用狀態；plugin 不得自行開執行緒 [D151] |
| `ctx.embed(texts)` | 把每段文字轉成向量，用平台的 embedding model。沒有設定 embedding 服務時為 `None`，plugin 這時也要能完成 [D231] | 和發佈時共用 gateway 的快取，並記下用到的 model。輸入指紋不含 embedding model，換 model 時已執行的單位不會自動重跑 |
| `ctx.log` / `ctx.metric` | 記錄與指標 | — |

> **實作現況**（handle 表）：
> - `inputs`、`prev` 已合併人的決定，但 record 上沒有 `review` 鍵（見第 4 節）。
> - `ctx.model.call` 與 `ctx.ocr.*`：核准清單（manifest 的 `models`）、依資料管理 project 的快取、`cache=False` 與操作者的強制重跑（driver 的 `refresh`）都已實作。Gateway 的紀錄 `control.gateway_log` 每次呼叫只記 `project`、`model`、`cached`，**不記送出的內容**，也不依 project 分開存放（D69、D107 未實作；`gateway.py` 開頭註明屬 M2）。全平台共用一把 gateway key，沒有依 project 計量。
> - `ctx.blob.read`：參數是名稱而不是 record id：本次輸入中來源 record 的 id，或 asset 名稱 `assets/<sha256>`；**任何** `assets/*` 都可讀，不限本次輸入所引用的 asset；讀取不記入實際輸入集合（`lineage.inputs_fp` 指到的清單一律是本單位的全部輸入）。
> - `ctx.blob.put`：asset 存在該 project 的 bucket；「隨 record 一起撤回」沒有實作（撤回本身未實作，見 1.6）。
> - `ctx.source` 不提供（與 skeleton 的規定相同）。
> - `ctx.map`：已實作，並行度由 `KMP_WORKERS`（預設 4）限制。
> - `ctx.log`、`ctx.metric` 是不做任何事的函式。

> **服務型 plugin 與本表**：D157 已確認：服務內部用什麼 model、OCR 與方法平台不管；服務在平台之外，`ctx.model`、`ctx.ocr` 的「經 gateway、計量、紀錄、快取、核准清單」對它不成立。服務內 `ctx.blob.read` 的範圍等協定細節**提案中**（D161），見 `openspec/changes/host-plugin-services`，未實作。

Plugin **不得**：存取暫存空間與隨套件交付的執行檔以外的檔案系統（原文「隔離環境以外的檔案系統」，依 D176 改寫）、資料庫、網路；讀取 `inputs` 以外的 record；保存跨次呼叫的狀態。~~執行環境以 project 為界隔離，上述限制由環境強制，不靠自律 [D74]。~~ **已取代（依 D176，2026-12-09）**：內建 plugin 在平台行程內執行，上述限制**不由環境強制**，由平台團隊審核（D122「換部件屬寫程式，須平台團隊審核」）與靜態的 import 掃描（`tests/test_dependency_rules.py` 禁止 `plugins/` import `kmp_platform`；擋不住讀環境變數或自行連線）維持。平台行程持有各資料管理 project 儲存與 gateway 的憑證，內建 plugin 與它們在同一個行程內。內建 plugin 的 model 與 OCR 呼叫仍經 gateway：這是 `ctx` 的行為，不靠隔離。服務型 plugin 的這些限制由服務所在的環境負責，平台無法強制（D156）。

Plugin **可**使用暫存空間，以及隨 plugin 套件交付的執行檔（例如頁面轉圖用的 LibreOffice）。暫存空間在該次執行結束後即清除，不得用來在兩次呼叫之間傳遞資料。（2026-12-09 依 D176：原文的「隔離環境內的」已刪去，沒有隔離環境。）

> **實作現況**：框架不提供也不清除暫存空間；用到的 plugin（`extract_pptx`、`extract_render`）自行以 `tempfile` 建立與清除。

**呼叫結果的快取** [D125]：gateway 對同一個資料管理 project、同一個 model 或引擎、相同輸入與選項的呼叫回傳上次的結果，不對外送出；快取不跨 project 共用。`ctx.model.call(…, cache=False)` 使該次呼叫不讀快取並以新結果覆寫，用於「同樣的輸入再問一次」的重試。操作者可指定一個 plugin 與處理單位，使它的一次執行整個不讀快取。

新增 handle 屬於 spec 變更，須走變更流程。

~~實作上 plugin 在隔離的行程中執行，SDK 把上述 handle 轉為對框架的呼叫。本節的函式簽名是 SDK 層的介面，隔離邊界在行程。~~ **已取代（依 D176、D160，2026-12-09）**：內建 plugin 在平台行程內執行，`ctx` 的 handle 是平台行程內的函式（`pipeline._execute` 組成），沒有隔離邊界。本節的函式簽名仍是 plugin 作者面對的介面 [D97]；服務型 plugin 在平台與服務之間另有行程間協定（**提案中**，見 `openspec/changes/host-plugin-services`，未實作）。

### 5.3 回傳

```python
@dataclass
class StageResult:
    outputs:   list[Draft]      # Draft = type + payload + support；不含 id、acl、version、state
    dropped:   list[Dropped]    # 未使用的輸入：input_id + reason（交代不變量）
    proposals: list[Proposal]   # 對要原樣保留的 record 的更新提議：replaces_id + Draft
    checks:    list[Check]      # plugin 自行發現的問題：level（error / warning / info）+ code + target + detail（選填的說明）
    metrics:   dict             # 自訂指標
```

Plugin 只交回 `Draft`。`id`、`lineage.inputs_fp`、`lineage.locators`、`acl`、`version`、`state` 一律由框架填寫。

> **實作現況**：框架讀 `outputs`、`checks`，`dropped` 只用來判斷交代（3.2），`reason` 不存；`proposals` 與 `metrics` 不讀也不存。

### 5.4 處理單位與執行

1. `unit_of_work` 決定框架如何切分輸入、逐單位呼叫與提交：`document`（一個來源版本）、`group`（Cluster 產生的一個群組；未與其他單元成群的單元自成一群）、`project`（整個 project 的 reviewed view，僅 Cluster 與 Compose 可用。2026-12-18 起 Synthesize 也可用，因為 `group` 沒有實作 [D197]）。
2. 執行、略過與提交的單位是（plugin, 處理單位）。一個 plugin 在一個單位失敗，不影響其他單位，也不影響同階段不讀它產出的 plugin；讀它產出的同階段 plugin 該單位不執行 [D118]。
3. 提交為原子動作：一個 plugin 在一個單位的輸出、捨棄清單、檢查結果一起生效，下游才看得到。
3a. 一個處理單位在上游階段還有待處理或失敗的非選用 plugin 時，框架不執行下游階段對該單位的 plugin。選用（`optional: true`）的 plugin 失敗或被關閉不阻擋下游；被關閉時它既有的輸出不再是現行輸出。
4. 時限與重試由框架負責。Plugin 逾時視為該單位失敗。
5. 輸入指紋含 plugin 的版本與 `cfg` 的雜湊。`deterministic: true` 且輸入指紋未變時，框架可略過執行。

> **提案中**：由 Dagster 呼叫 `pending`／`run_unit`、每個 plugin 一個 asset（D159），見 `openspec/changes/run-on-dagster`；服務型 plugin 連不上時不提交、維持待處理（D161 第（4）項），見 `openspec/changes/host-plugin-services`。兩者都未實作。
>
> **實作現況**：第 1 點：只有 `document` 與 `project` 兩種單位，`group` 沒有實作（`pipeline.plan` 的註記）。第 2、3、3a 點：已實作（`pipeline.plan`、`storage.commit` 在一個交易內寫入輸出與檢查結果）。第 4 點：框架對內建 plugin 沒有時限，也不重試 plugin。服務型 plugin 超過註冊的逾時時，不記為失敗，單位維持待處理，補完之前不能發佈（D255，2026-12-27）。gateway 對外呼叫有 600 秒逾時與暫時性失敗的重試，那是對外呼叫，不是 plugin。第 5 點：輸入指紋未變時框架一律略過，不論 `deterministic` 為何（`pipeline.plan` 不讀這個欄位）。另：輸入變成空的時候不執行，舊輸出會留著（`pipeline.plan` 的註記）。 例外：人的決定讓輸入變成空的時候會執行，並清掉舊輸出（D288）。

### 5.5 各階段的補充

| 階段 | 補充規定 |
|---|---|
| Acquire | 輸出 `core/source`。副本與來源逐位元一致。Classification 與 owner 由操作者提供，connector 只負責帶入 [D80] |
| Extract | **以讀者看到的畫面為準** [D128]：讀者看不到的內容（畫面外、被裁掉、被完全遮住、標為隱藏）不產出節點，只留一筆 `info`；讀者看得到的內容不得因為不在一般的元素清單中而遺漏（母片、背景、圖片填滿）。不在畫面上但作者刻意保留的內容（隱藏的容器、備忘稿）擷取並標為 `retained` [D129]。輸出使用第 2 節的共用 type，每筆帶 `origin`，框架會核對：`native` 的 `support` 必須指向來源版本，`ocr` 與 `model` 必須有 gateway 回報的 model [D133]。直接取自來源的節點，`support` 指向來源版本並帶 locator；由其他節點衍生的節點（OCR、圖片描述、版面區塊、整頁關係）指向那些節點。人可感知的資訊不得遺失 [D32]。**補強不取代** [D117]：OCR 與視覺 model 的結果各自成一筆 record，不得取代原生文字，也不得互相取代；兩者不一致時記 warning 送審，不自動擇一 |
| Cluster | 輸出只能是 `core/relation`。範圍限於單一 project [D20] |
| Synthesize | Pass-through 為 identity：輸出 record 與輸入相同，不產生新 id。有 plugin 時，輸出疊在單元之上，單元仍原樣通過 [D198]。知識的數字與代號要出自引用的單元 [D203] |
| Compose | 輸出項目的 `support` 即「輸出項目到上游的對照表」。輸出必須可由上游完整重建 [D46] |

---

## 6. Artifact 與發佈

```jsonc
{ "artifact": "dp_fab12_yield/chunks",       // 名稱在 project 內唯一；grant 的對象，涵蓋全部部件 [D52, D83, D178]
  "version":  "2026-12-06.1",                // 不可變；一個版本含全部部件 [D178]
  "snapshot": "<reviewed view 的一致切面 id>", // 全部部件同一個快照
  "parts": [                                  // 這個版本實際有的成品部件（提案中，見下）
    { "part":     "chunks",                   // 部件名，artifact 內唯一
      "type":     "retrieval",                // retrieval | rdb | files | graph
      "location": "dp_<key>_<h>",             // 該部件版本的位置
      "composer": { "plugin": "core.compose.chunks", "plugin_version": "0.2.0" },
      "cfg":      { … } } ] }
```

**已由 D178 取代（2026-12-10）**：原範例一個版本只有一個 `composer` 與 `cfg`（一個 artifact 一種格式，D83 的 `artifact version = (snapshot, composer@version, cfg)`）。現行規則（已確認、未實作）：一個 artifact 由若干成品部件組成；一個版本包含全部部件，全部取同一個快照、一起換版。以下為**提案，待需求方確認**：每個部件記型別、位置、composer 與 `cfg`，版本身分改為 `(snapshot, {部件: (composer@version, cfg)})`（Q15：部件可來自不同 composer）；每個版本記自己的部件清單，宣告的變更自下次發佈生效（Q13）；每個部件一個位置，`<h>` 為 `sha1(<artifact 名稱>@<版本>/<部件名>)` 前 10 碼（Q17）。

1. 發佈是資料管理 project 的明確動作，產生一個不可變的 artifact version（內容版本），並移動 `current` 指標（最新發佈的內容版本）[D78, D83]。平台從內容版本做出加工版本，包含各部件的位置與向量，寫法是 `<內容版本>-b<N>`，完成後不再修改 [D235]。取用方還讀不到。資料提供者 release 一個完成的加工版本，平台移動 `released` 指標並記錄，取用方才讀得到。退回舊版就是 release 舊的版本 [D236]。
2. 審核政策為 `all` 的階段，snapshot 只含 `human-reviewed` 的 record [D44]。
3. Chunk set 的 artifact 名稱固定為 `<資料管理 project>/chunks` [D111]。（提案中，D178 的待確認點 Q18：視為已宣告、只含一個檢索索引部件 `chunks`（composer 為 `core.compose.chunks`）的 artifact，既有版本不重寫。）
4. Artifact version 連同快照當下的 lineage 一起發佈：每個輸出項目的上游 record（`id`、`type`、`rev`）與來源位置。上游 record 的 `payload` 不隨之發佈 [D109]。
5. （2026-12-10 新增）成品部件之間可以互相引用；發佈時平台必須檢查每個引用的目標存在於同一個 artifact 這次要發佈的部件中，任一個不存在時整次發佈不上架，並列出違反的引用 [D178]。（已確認、未實作。）引用的表示法（payload 的 `refs`）、「存在」的判斷（目標部件本次要發佈的紀錄中至少一筆是該鍵）、不得跨 artifact 引用（Q10）為提案，待需求方確認；見 `openspec/changes/define-artifact-formats`。

> **提案中**：四種格式（檢索索引、RDB、檔案系統、graph）落在 Milvus、PostgreSQL、MinIO（D162），內容由 pipeline 提供者的 Compose 決定（D164），一次發佈把同一 project 宣告的全部 artifact 從同一快照一起發佈（D165）；D162、D164、D165 在決策紀錄已確認，容器、寫入與發佈的細節（D167）待確認。見 `openspec/changes/define-artifact-formats`，未實作。
>
> **已由 D178 取代（2026-12-10）**：上段的「四種格式」與 D165 的「一個 artifact 一種格式」。現行規則（已確認、未實作）：四種是成品部件的型別，一個 artifact 由若干部件組成（例如 GraphRAG ＝ 關係圖＋表格＋檢索索引），同一型別可有多個部件、各有名稱；grant 只到 artifact，涵蓋全部部件；部件間引用在發佈時檢查（第 5 點）；不做成品樣板，pipeline 提供者直接宣告部件清單。發佈的機制（有待處理單位時拒絕、寫完後重算快照比對）沿用到部件，artifact 內全部部件同一快照。以下為**提案，待需求方確認**（D178 的待確認點）：同一 project 的全部 artifact 是否仍一次發佈、同一快照（Q5，建議保留）；部件的宣告 `artifact.define(project, name, parts=[{name, type, composer, label?}])` 與紀錄對到部件的規則（Q6）；同一筆紀錄可進多個部件或 artifact（Q7）；空部件可發佈（Q16）；control plane 的 `artifact_parts`、`artifact_part_versions` 兩張新表。見 `openspec/changes/define-artifact-formats`。
>
> **實作現況**：只有 chunk set（`artifact.publish` 拒絕 `<project>/chunks` 以外的名稱）。每個 artifact version 一個 Milvus collection。lineage 隨每筆發佈（第 4 點已實作）：D194 之前存在每筆的 `meta` 中，之後存在與 collection 同名的 PostgreSQL schema 的 `lineage` 表，`meta` 只放 envelope（2026-12-18）。`control.artifact_versions` 存 `name`、`version`、`collection`、`at`、`embed_model`、`snapshot`，**沒有** `composer`、`cfg`。這裡的 `snapshot` 是內容快照的物件名稱（D235），不是上面範例的一致切面 id。第 2 點（D291，2026-12-30）：審核政策是 project 層級的設定，值是 `none`（預設）或 `all`。`all` 時，要發佈的項目中只要有一筆不是 `human-reviewed`，整次拒絕發佈，不略過那些項目。處理報告由平台產生，沒有上游紀錄，所以不檢查。`producer` 有 `model` 而不能提交決定的 record（例如用 model 的 Compose 的輸出）沒有辦法成為 `human-reviewed`，所以 `all` 時擋住發佈，訊息說明原因。內建 plugin 沒有這種 record。還沒有做：依階段設定（D42）、`flagged`、`sample`。發佈不是 project 管理者的授權動作：程式沒有檢查呼叫者。Release 同樣沒有檢查呼叫者（`artifact.release`）。版本號取自 `control.artifacts.last_version` 計數器，不重複使用，兩次發佈同時進行不會得到同一個號碼。發佈不是原子的：先建 Milvus collection 並寫入，之後才在 PostgreSQL 的交易中寫版本與移動 `current`；中途失敗時 collection 留下而沒有任何紀錄指向它（`artifact.publish`）。D178 之後（2026-12-10 更新）：`<project>/chunks` 仍走 `artifact.publish`，一個版本一個 collection。由部件組成的成品走最小版本 `artifact.publish_parts`：依部件清單選紀錄、檢查部件間引用（第 5 點，不過時整次拒絕）、檢查型別、存一份內容快照。`artifact.build` 再從內容快照寫出每個部件的位置，並在 `control.artifact_build_parts` 記「加工版本 → 部件 → 位置」（D235）。`artifact.build` 也從同一份快照產生四個平台部件：`okf_bundle`、`okf_links`、`okf_catalog`、`rag_chunks`。它們的項目取全部來源中最嚴格的 `classification`。`okf_` 與 `rag_` 開頭的部件名保留給平台，`publish_parts` 拒絕。只有 `rag_chunks` 建向量。`search` 不給 `part` 時查 `rag_chunks`（D237）。四種型別的寫入在 `formats.py`。平台已用它發佈三份成品：GraphRAG（5 個部件）、OKF（4 個）、AAS（4 個）。之後另有 Naive RAG、Hybrid Search RAG，以及通用 OKF Compose（`core.compose.okf_any`）轉出的兩份 OKF 成品（各 4 個部件，2026-12-17）。仍沒有：宣告表 `artifact_parts`、同一快照的比對與一起換版、purge、撤回過濾；composer 只記名稱，不記版本與 `cfg`。

---

## 7. Access layer 介面

本平台止於 access layer 的交付 [D173]。另一個團隊開發的 agent 與其他應用一樣，是 access layer 的取用方。下列保證在 access layer 內執行，與取用方是誰無關 [D173]：成員資格與 grant（7.2）、principal 可為人或 agent（7.2）、收緊立即生效（7.3 第 4 點）、不洩漏存在性（7.3 第 3 點）、每筆回傳的 envelope 帶來源 project 與 locator（7.1）、取用紀錄（7.3 第 6 點）。（原列的「帶 classification」已由 D177 取代：欄位仍在，平台不解讀。）交付之後的義務不由本平台強制，見 8.4。

> **已決定（D179，2026-12-10）**：取用方的 agent 經 MCP 取用成品。仍未決：token 驗證與 rate limit、MCP 工具定義由誰維護（D171），待需求方與對方團隊決定（`design-notes.html` 第 12 節「Agent 劃出範圍的後果」）。
>
> **實作現況**：`access.query`、`access.trace` 是平台行程內的 Python 函式，有 grant 檢查。`kmp_platform.mcp_server` 把四種型別的查法包成 MCP 工具（stdio，本機示範），**沒有權限把關**：不檢查 grant、不寫取用紀錄、不做撤回與審核過濾。沒有對外的網路埠。

### 7.1 Envelope

所有 binding 回傳的每個項目都是同一個形狀 [D88]。

```jsonc
{ "item_id":        "…/a-51d0c3e2",
  "artifact":       { "name": "dp_fab12_yield/chunks", "version": "2026-12-06.1",
                      "part": "chunks" },    // 成品部件名（提案中，見下）[D178]
  "content":        { /* 依成品部件的型別 */ },
  "classification": "B",
  "source_project": "dp_fab12_yield",
  "review":         "human-reviewed | auto-passed",
  "state":          "active | stale",
  "locators":       [ { "source": "v_7f3a…", "page": 12, "region": [ … ] } ],
  "retained":       [ "notes" ] }          // 選填：內容有一部分來自作者保留、但不在畫面上的內容時，列出種類 [D136]
```

`locators` 即該項目的 `lineage.locators`。`retained` 由平台在發佈時沿 lineage 收集，不依賴下游 plugin 傳遞；全部內容都在畫面上時省略。

`flagged` 與 `tombstoned` 的項目不會出現在回應中。

`classification`：**已由 D177 取代（2026-12-09）**。原為框架計算、供取用方與 handling rules 判斷的等級；現在暫定保留為 pipeline 提供者自填的標籤，平台不解讀（D177 的解讀，待需求方確認；另一選項是整個移除）。欄位暫留在 envelope 中，取用方不得以它作為取用權的依據，取用權只由 grant 決定。**實作現況**：程式仍計算，待後續移除或改為純標籤。

> **提案中**：聚合結果、目錄、`describe` 以「合成項目」回傳，envelope 加選填的 `based_on`（D170）；見 `openspec/changes/access-four-formats`，未實作。
>
> **已由 D178 取代（2026-12-10）**：原 `content`「依 artifact 格式」。一個 artifact 有多個成品部件後（已確認、未實作），每筆項目來自其中一個部件，`content` 依該部件的型別。以下為**提案，待需求方確認**：`artifact` 加 `part`（部件名），為 additive 變更（第 9 節）；`item_id` 仍為該筆的 `rid`，同一筆紀錄可出現在兩個部件（Q7），所以項目以 `artifact.name`、`version`、`part` 與 `item_id` 一起識別。見 `openspec/changes/access-four-formats`。
>
> **實作現況**：envelope 在發佈時整份寫進 Milvus，查詢時只補上 `artifact` 的名稱與版本（`artifact.publish`、`access.query`）。所以 `classification`、`state` 是發佈當下的值，不反映之後的撤回（classification 的上調已由 D177 取代）；`review` 是發佈當下的 `human-reviewed` 或 `auto-passed`（第 4 節）。`access.query` 不依 `state` 或 `review` 過濾：目前發佈只取 `active` 且沒有 `flagged`，所以回應中不會出現這兩種，但撤回實作之後，已撤回的項目仍會被回傳，直到查詢加上過濾（D163）。

### 7.2 請求

每個請求必須帶：

| 欄位 | 內容 |
|---|---|
| `principal` | 由 Keycloak token 驗證的身分：人（user）或 agent（client）[D60, D94] |
| `access_project` | 本次請求所用的調取 project。只使用這一個 project 的 grant [D59] |
| `on_behalf_of` | 選填。Agent 代某個人執行時，該人的身分。該人必須是同一個調取 project 的成員，否則拒絕 [D60, D103] |

Access layer 每次請求即時查詢成員資格與 grant，不依賴 token 內的授權資訊 [D94]。

> **未確認**（D173 的後果）：`on_behalf_of` 原由本平台的 agent 邊界代理帶入（第 8 節），現由對方的 agent 自填；access layer 只能檢查該人是否為成員，無法確認該人確實提問。是否接受、或要求對方轉交使用者的 token，待需求方與對方團隊決定（`design-notes.html` 第 12 節）。
>
> **實作現況**：`principal` 是呼叫端傳入的字串，沒有 Keycloak token 的驗證。成員資格與 grant 每次請求即時查 `control.members`、`control.grants`（已實作）。`query` 檢查 `on_behalf_of` 的成員資格；`trace` 沒有 `on_behalf_of` 參數。`control.grants` 只有 `(access_project, artifact)` 兩欄：沒有 `design-notes.html` 2.1 規定的用途、到期日，也沒有申請者與核准者。

### 7.3 操作

Skeleton 實作 Query 與 Trace；其餘三個只定義簽名 [6]。

```python
query(artifacts: list[ArtifactRef], request: dict, *, review: "any" | "human-reviewed" = "any") -> list[Envelope]
trace(item_id: str) -> Lineage          # 由項目追回上游 record 與來源位置，見第 5 點
discover(filter: dict) -> list[CatalogEntry]
request_grant(artifact: str, purpose: str) -> RequestId
report(item_id: str, kind: str, note: str) -> ReportId
```

1. `ArtifactRef` 為 `name`（跟隨 `released`）或 `name@version`（鎖定，只接受 release 過的版本）[D83, D236]。`version` 是 `<內容版本>-b<N>` 時鎖定那個加工版本，只有內容版本時取它最近一次 release 的加工版本。回應的版本一律是完整的寫法 [D235]。還沒有 release 的 artifact 或版本，回應與「不存在」相同。
2. ~~`request` 的內容依 artifact 格式而定。~~ **已由 D178 取代（2026-12-10）**：`request` 的內容依所指定成品部件的型別而定（一個 artifact 不再只有一種格式；已確認、未實作）。Chunk set 為 `{"text": <查詢文字>, "top_k": <筆數>}` [D111]。（提案中：`request.part` 指定部件；`search` 可省略，省略時查全部檢索索引部件，只在恰好指定一個 artifact 時可帶；其他操作在該 artifact 只有一個該型別的部件時可省略，否則必填（`describe` 一律可省略，`follow` 只在 artifact 只有一個部件時可省略）；`op` 與部件型別不符回 `bad_request`。）
3. **不洩漏存在性** [D14, D104]：artifact 未上 catalog 時，對沒有 grant 的呼叫者，回應必須與「不存在」無法區分。已上 catalog 的 artifact 則明確回覆「沒有 grant」，使呼叫者知道可以申請。
4. **收緊立即生效**：tombstone、<s>classification 上調、</s>grant 撤銷，對所有 artifact version 立即生效，含被鎖定的舊版 [D79]。（「classification 上調」已由 D177 取代：不再是一種收緊。）
5. `trace` 只讀取隨 artifact version 發佈的 lineage，且只回傳呼叫者有 grant 的範圍 [D109]。（提案中，D178：在呼叫者有 grant 的 artifact 的全部成品部件中找；`Lineage` 的形狀不變。）`Lineage` 的形狀為 `{"records": [{"id", "type", "rev"}…], "sources": [{"source": <來源版本 id>, "locator": {…}}…]}`。
   - **實作現況**：`access.trace` 只在 `<project>/chunks` 中找。MCP 的 `trace` 在指定的一份成品的全部部件中找，回傳來源編號、檔名、位置，以及上游的 id 與 type。檔名讀自同一個版本的處理報告（D278）。
6. ~~每次呼叫都寫入 audit：principal、access_project、操作、涉及的 item_id。~~ **已取代（依 D174、D175 (1)–(5)，2026-12-09）**：每次呼叫（含被拒、錯誤、逾時）都寫入一筆**取用紀錄**，access layer 不再寫 audit。取用紀錄存於 PostgreSQL 中另立的 schema `access_log`，只追加，access layer 以只能 insert 的帳號直接寫入。每筆記：時間、principal、access_project、on_behalf_of、操作、請求的 artifact 與解析到的版本、<s>格式</s>（已由 D178 取代：提案中為每個實際查到的成品部件一項 `{name, version, part, type}`；解析到的部件不只一個時（例如一次 `search` 查多個部件），回傳項目記成 `{artifact, part, item_id}`，見 `openspec/changes/record-access-usage`）、請求本身（含查詢文字與條件值，原樣）、status、回傳項目的 item_id、筆數、回應大小、耗時<s>、回傳項目的機密等級分布</s>（等級分布已由 D177 取代）。不記：回傳的內容本身、回應的錯誤文字、憑證與 token。寫不進去時，該次取用失敗、不回傳。
   - **本版範圍**（`record-access-usage` design 3、Risks）：這一版**不另立帳號**，`access_log` 與其他 schema 用同一個資料庫帳號，所以「以只能 insert 的帳號寫入」在這一版不成立；D175 (2) 以另立 schema 隔開讀者的理由（control plane 與 pipeline 服務讀不到查詢內容）在帳號分離之前也不成立。是否本版就分離帳號，列為待決（`design-notes.html` 第 12 節）。
   - **未決**：取用紀錄誰能讀、保留多久；查詢條件值可能抄自內容，是否視同 D73 的混放（D175 (6)，`design-notes.html` 第 12 節）。
   - **實作現況**：仍寫 `control.audit`（`access.query`、`access.trace` 呼叫 `control.audit`），欄位只有 `at`、principal、access_project、on_behalf_of、操作、status、item_id；沒有 artifact 與版本、格式、請求內容、筆數、大小、耗時。`trace` 的紀錄 on_behalf_of 一律為空。寫入是同步 insert，失敗時例外往上丟、查詢不回傳，與「寫不進去即失敗」相同。`access_log` 的定義見 `openspec/changes/record-access-usage`（提案中，未實作）。
7. Access layer 不生成答案 [D58]。

> **提案中**：RDB、檔案系統、graph 的取用操作沿用 `query`、以 `request.op` 區分（D168）；`discover` 只回 catalog 資訊、形狀由 `describe` 回傳（D169）；把關順序、分頁與各項上限（D172）。見 `openspec/changes/access-four-formats`，未實作。
>
> **D178 之後（2026-12-10，提案，待需求方確認）**：`op` 依成品部件的型別而定，請求以 `request.part` 指定部件（規則見第 2 點）；把關第 3 步改為「`op` 須屬指定部件的型別」；`describe` 沒有 `part` 時回部件清單與各部件的形狀，有 `part` 時只回該部件；`discover` 每筆回 `{artifact, parts: [{name, type}], source_project, granted}`（Q12）；新增固定查法 `follow`，沿 `refs` 或以 `{part, key}` 取同一個 artifact 中目標部件的項目，走完整的把關（Q11）；引用的目標看不到時從回傳的 `refs` 中拿掉（Q9）。Grant 只到 artifact（已確認）：有 grant 即可讀全部部件。
>
> **實作現況**：`query` 的簽名多了 `principal`、`access_project`、`on_behalf_of` 三個參數（7.2 的欄位），沒有 `review` 參數，回傳 `{"status": "ok" | "no_grant" | "not_found", "items": [envelope…]}` 而不是 envelope 的清單。`artifacts` 為空時查詢該調取 project 有 grant 的全部 artifact（本文未定義，暫定，見 `design-notes.html` 第 12 節）；呼叫者不是成員且 `artifacts` 為空時，回傳 `ok` 與空結果，而不是拒絕，audit 也記為 `ok`。`discover`、`request_grant`、`report` 沒有實作（與本節「其餘三個只定義簽名」相同）。第 3 點：已實作，依 `control.data_projects.catalog_listed` 回 `no_grant` 或 `not_found`。第 4 點：grant 每次即時查，但程式沒有撤銷 grant、tombstone 的操作（driver 的 `revoke` 標為 M2、`withdraw` 標為 M3）；上調 classification 的操作也沒有，D177 之後不再需要。第 5 點：已實作，在呼叫者有 grant 的 artifact 的所有 release 過的版本中找該 item_id。D178 之後（2026-12-10 更新）：`access.query` 仍只查 chunk set，不帶 `part`。由部件組成的成品只能經 MCP server 查（見第 7 節開頭的實作現況），它以「成品名＋部件名」指定部件，查法有 `discover`、`describe`、`search`、`select`、`list`、`read`、`match`、`traverse`、`follow`。

---

## 8. Agent template 介面（已移除：不在本平台範圍）

**已移除（依 D173，2026-12-09）**：agent 改由另一個團隊開發，本平台止於 access layer 的交付。本節的 agent manifest、`AgentContext`、agent 邊界代理、managed／sandbox runtime、agent memory 不再由本平台定義或實作。條號 8.1–8.3 保留，供其他文件的引用對得上；原文見 0.10-draft（git commit `38b7e1b`）。

仍由 access layer 保證、與取用方是誰無關的事，在第 7 節已有條文涵蓋：

| 原本經第 8 節提供的保證 | 現在的條文 |
|---|---|
| 一個 agent 恰屬一個調取 project，只用該 project 的 grant（原 8.1） | 7.2 `access_project`；principal 可為人或 agent（7.2 `principal`，D60） |
| 查詢與追溯自動帶 principal 與 access_project（原 8.2「進入」） | 7.2：每個請求必帶；由誰帶入見 7.2 的未確認註記 |
| 撤回、grant 撤銷<s>、等級上調</s>立即生效 | 7.3 第 4 點（等級上調已由 D177 取代） |
| <s>回傳帶等級</s> | 已由 D177 取代：7.1 `classification` 平台不解讀 |
| 不洩漏存在性 | 7.3 第 3 點 |
| 每筆回傳的形狀與出處 | 7.1 envelope（`locators`、`source_project`） |
| 誰讀了什麼有紀錄 | 7.3 第 6 點（取用紀錄） |

> **實作現況**：repo 內既有的 agent 程式與測試沒有動（`agents/qa`、`packages/kmp-platform/src/kmp_platform/agent_runtime.py`、`packages/kmp-sdk/src/kmp/agent.py`、driver 的 `deploy_agent`／`ask`、`tests/acceptance/agents/`）。需求方 2026-12-09 決定先保留不動，當作 access layer 的測試取用方（`design-notes.html` 第 12 節「Agent 劃出範圍的後果」第 7 項，需求方原話：「都沒問題」）；之後的處置再由需求方決定。它們是 0.10-draft 第 8 節的實作，不再是本文的契約。

### 8.1 註冊（manifest）

**已移除（依 D173）**。

### 8.2 Handler 與 context

**已移除（依 D173）**。

### 8.3 規則

**已移除（依 D173）**。原第 1–4 點的義務見 8.4。

### 8.4 移交給取用方的義務

原本由本平台的 agent template 與邊界代理保證的義務（11 項），D173 之後本平台沒有強制點。義務表已併入 [docs/interfaces/interface-agent-team.md](https://github.com/yiting-tom/KnowledgeManagementPlatform/blob/b7acd51/docs/interfaces/interface-agent-team.md) 第 6 節。是否要求對方團隊承擔，待需求方與對方團隊確認（`design-notes.html` 第 12 節「Agent 劃出範圍的後果」）。

---

## 9. 穩定度

| 項目 | 穩定度 | 節 |
|---|---|---|
| 契約欄位、id 規則、指紋、state | stable | 1 |
| Type 的格式與 registry 規則；`core/source`、`core/relation` | stable | 2 |
| 三條框架層不變量、穩定性規則 | stable | 3 |
| 審核紀錄的形狀 | stable | 4 |
| Plugin 的函式簽名、`StageResult`、handle 清單 | beta | 5 |
| Envelope 欄位、請求必帶的欄位 | stable | 7.1、7.2 |
| Access 操作的簽名 | beta | 7.3 |
| ~~Agent manifest 與 `AgentContext`~~ 已移除（依 D173） | — | 8 |
| `core/node.*`、`core/unit.*`、`core/knowledge.*`、`core/chunk` 的 payload | alpha | 2 |

Stable 的項目在 M0 之後變更，須附 migration。Envelope 的 `artifact` 加 `part`（D178，提案中，7.1）是 additive 變更，不須升版。

---

## 10. 審閱紀錄

### 10.1 已決定

| 事項 | 決定 |
|---|---|
| 實作語言 | 平台、plugin、agent 一律使用 Python [D97]（agent 部分不在本平台範圍，依 D173） |
| id 的 scope 前綴與碰撞序號（1.1） | 採用 [D98] |
| `version.fingerprint` 列入契約（1.2） | 採用 [D99] |
| 內容不變量只檢查數字（3.3） | 採用 [D100] |
| `rev` 的語意（1.5）、`ctx.blob.put`（5.2）、`unit_of_work`（5.4）、envelope 的 `state`（7.1）、一個 agent 恰屬一個調取 project（8.1；不在本平台範圍，依 D173） | 團隊審閱無異議（2026-12-06） |
| 各機密等級的處理規則、sandbox 可取得的資料 | <s>暫不定義；機制保留 [D101]</s>（sandbox 隨第 8 節移除，依 D173）。已由 D177 取代：平台不處理機密等級，不保留機制 |

### 10.2–10.10 各版的修正

0.3-draft 到 0.10-draft 的修正紀錄已移到 [docs/archive/A1-review-history.md](https://github.com/yiting-tom/KnowledgeManagementPlatform/blob/b7acd51/docs/archive/A1-review-history.md)。這些修正都已寫進本文的條文。

## 11. 與驗收測試的對應

| 測試 | 依賴本文的 |
|---|---|
| 1 回答可引用到頁 | 1.3、3.1、7.1 `locators`、8.2 `emit`（已移除，依 D173）。命中的定義：標準答案的頁在引用的頁之中，且引用不超過三頁 [D111] |
| 2 無 grant 取不到 | 7.2、7.3 第 3 點 |
| 3 儲存不混放 | 1.4 第 1 點 |
| 4 撤回與撤銷立即生效 | 1.6、7.3 第 4 點、8.2 `memory`（已移除，依 D173） |
| 5 審核不被重跑覆蓋 | 1.2、3.4、第 4 節 |
| 6 版本鎖定 | 第 6 節、7.3 第 1 點 |
| 7 model 呼叫全經 gateway | 1.5 第 3 點、5.2、8.2（已移除，依 D173） |
| 8 agent 邊界 | 8.2、8.3（已移除，依 D173） |
| 9 換 plugin 不改框架 | 第 2 節、5.1–5.4 |

> **D173 的影響**：測試 1、4、7、8 依賴第 8 節的部分失去對象；測試 7 的「全經 gateway」對服務型 plugin 也不成立（D157）。測試如何改（第 12 節的建議是只驗 access layer 端的保證，例如測試 1 改為查詢結果帶到頁的 locator、測試 8 移除）待需求方決定。
