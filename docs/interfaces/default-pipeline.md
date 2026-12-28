# 預設 pipeline：主題分群、主題綜合、知識 Compose

給 pipeline 提供者。本文說明預設 pipeline 的後半段：三個 plugin 怎麼分工、彼此的契約、設定與限制。怎麼跑、怎麼調整見 [`samples/pipeline/README.md`](../../samples/pipeline/README.md)。決策見根目錄 `design-notes.html` 的 D197–D204。16 種格式、Cluster 與 Synthesize 的改動見 D220–D232。程式彙整見 D248、D249。用真實 model 量測後的改動見 D238–D241、D244–D247、D253 與 [第 9 階段的實驗](../experiments/general-pipeline-stage9.md)。

## 1. 全貌

Extract 讀 16 種副檔名：ppt、pptx、pdf、xls、xlsx、xlsm、csv、txt、md 與影像檔（png、jpg、jpeg、webp、tif、tiff、svg）。下圖以 PPTX、PDF 為例。圖片的成本見第 8 節。資料清單（csv）見 1.1 節。外部工具見 1.2 節。

```
PPTX／PDF → Extract → Densify ─┬─ core/unit.page@0、core/unit.fact@0 ───────────────┐
                               └→ core.cluster.topics → core/relation@1 ─────────────┤
                                  core.synthesize.topics → core/knowledge.insight@0 ─┤
                                                                                     ↓
                     core.compose.knowledge → topics、insights、evidence 三個部件的紀錄
                     core.compose.sheets（資料清單）→ sheets、sheet_cards 兩個部件的紀錄
                                                                                     ↓ 發佈
                     <project>/knowledge ─ 平台加工 → 另加 okf_bundle、okf_links、okf_catalog、rag_chunks
```

- Cluster 與 Synthesize 的輸出疊在單元之上。下游同時讀得到關係、知識與單元（D198）。
- 三個 plugin 都是選用的（`optional: true`），處理單位都是 `project`。關掉任何一個，pipeline 照常走完。
- 預設只發佈一份成品 `<project>/knowledge`（D237）。第一階段的部件是 `topics`、`insights`、`evidence`、`sheets`、`sheet_cards`、`report`。平台加工時從它們做出 OKF 頁與檢索段落。只有 `rag_chunks` 有向量。
- 2026-12-25 之前的 `okf-knowledge`、`rag-knowledge`、`naive-rag` 不再更新，也不會自動刪除。`run.py clean` 會刪掉它們。
- 發佈時，平台為 `<project>/knowledge` 附上處理報告（files 部件 `report`，composer `core.platform.report`）。報告列出每個來源的狀態、頁數、事實數與 check。Cluster 對某個檔的內容有 warning 或 error 時，那個檔的 `notes` 寫出代碼與筆數（D258）。沒有 plugin 認領的來源記 warning `source_unclaimed`（D220、D231）。
- 有服務斷線沒補完的單位時，不發佈成品（D253）。`build` 印出哪個服務、幾個單位、哪些檔案。它先處理完其他文件的 document 層，不跑 Cluster 之後的階段。服務恢復後再執行 `build`，不必帶檔案。已發佈的版本不變。使用 Dagster 時，平台自動再試，同一個輸入最多 3 次（D256）。
- 不要一份檔案時，執行 `run.py remove 來源id`，再執行 `build`。它只停用，不刪除，可以用 `restore` 還原。已發佈與 release 的版本不變（D254）。
- `run.py build` 發佈成品（內容版本），再從它做出加工版本（含 OKF 頁、檢索段落與向量），不做 release。加工時沒有轉換的資料與原因，在結束時印出。資料提供者執行 `run.py release <成品名> [版本]` 之後，取用方才讀得到（D235、D236）。
- 做加工版本失敗時，內容版本還在。執行 `run.py rebuild` 只重做這一步。
- 平台的轉換規則與通用 OKF Compose 相同。主題頁是它對 graph 部件的一般處理：一個點一頁，指到這個點的段落併進這一頁（D182、D192）。
- 文件改版時，上傳的人選「取代」（`--replace`）或「兩份都有效」（`--keep-both`）。新版處理成功、而且沒有 error 級的 check 後，舊版才停用。有 error 時，看過處理報告的人可以接受它（`run.py accept`）。舊版可以還原（`run.py restore`）。不要的新版可以移除（`run.py remove`）。操作見 [`samples/pipeline/README.md`](../../samples/pipeline/README.md) 的「文件改版」（D250–D252）。

### 1.1 資料清單（csv）

csv 由 `core.extract.sheet` 讀成一頁（`kind: sheet`，`label` 是「sheet「CSV」」）。csv 一律是資料清單（`layout: list`）。清單的列不逐列變成事實：

- `core.densify.facts` 為每張清單產生一筆表說明（`origin: program`，不呼叫 model）。表說明有欄名、型別、計數、min 與 max、最常見的值、3 列樣本。它照一般的事實進 Cluster 與 Synthesize。
- 平均超過 `long_text_chars`（30 字）的文字欄，與鍵欄一起逐列變成事實（術語表的說明）。
- `core.compose.sheets` 把每一列寫進 `<project>/knowledge` 的 rdb 部件 `sheets`，每張清單一張表卡寫進 files 部件 `sheet_cards`。Agent 以 MCP 的 `select` 查列。每列有固定欄 `source`、`page`、`row`（原檔的列號）。
- 表卡轉成 OKF 頁（`sheet_cards/<表名>.md`），也切成檢索段落。`sheets` 的每張表另有一頁（`sheets/<表名>.md`），完整的列在 CSV 附件。
- 超過 200 列的表不逐列切段。`rag_chunks` 只有一段欄位說明，列要用 `select` 查。
- 隱私：表說明與表卡帶樣本列與最常見的值。`sample_rows`、`top_values` 設成 0 時不帶。

設計見 `openspec/changes/general-pipeline-formats/design.md` 4.7、5 節。

### 1.2 外部工具

三種格式要外部工具。伺服器沒有這些工具時，其他格式照常處理。

| 格式 | 讀的 plugin | 外部工具 | 沒有工具時 |
|---|---|---|---|
| ppt | `core.extract.pptx`、`core.extract.render` | LibreOffice（`soffice`）把 ppt 轉成 pptx | 拒收 `converter_missing` |
| xls | `core.extract.sheet` | LibreOffice 把 xls 轉成 xlsx | 拒收 `converter_missing` |
| xlsx 內的 EMF、WMF 圖片 | `core.extract.sheet` | LibreOffice 轉成 PNG | 略過這張圖，留 warning `unsupported_image`。其他內容照常 |
| svg | `core.extract.image` | 先用 Python 套件 `resvg_py` 轉圖，沒有時用 LibreOffice | 只輸出 SVG 的文字，留 warning `svg_render_failed` |
| pptx | `core.extract.render`（轉圖） | LibreOffice 把 pptx 轉成 PDF | 拒收 `converter_missing`。`core.extract.pptx` 照常讀原生內容 |

- 副檔名是 ppt 或 xls、內容是 zip 時，plugin 直接讀，不轉檔。內容是 HTML、CSV 或其他格式時拒收 `format_mismatch`。加密的檔在轉檔前拒收 `encrypted`。
- 轉檔後的文件有 info `converted_from_legacy`。provenance 指向原檔。
- xls 轉檔時 LibreOffice 重算全部的 formula。用到 volatile 函式或外部參照的 cell 的 text 留空，並有 warning `legacy_recalculated`。
- LibreOffice 每次用一個新的暫時 profile，關掉 macro、不更新連結、擋下外部連結（design 10.3）。逾時時程式終止整個程序群組。版本低於 24.8.4 時有 warning `office_outdated`。
- 環境變數 `KMP_NO_TOOLS=1` 讓程式當作沒有 LibreOffice 與 `resvg_py`。用它在有工具的機器上重現伺服器的情況：`KMP_NO_TOOLS=1 uv run pytest -q`，需要工具的測試略過。

合成資料：`samples/gen_formats.py` 產生 design 11.2 的八組資料與已知答案，見 [`samples/README.md`](../../samples/README.md)。

### 1.3 原子事實的核對與重問

`core.densify.facts` 0.5.0 起，表格以外的內容依下列規則處理：

- 每頁重複的版面文字不進事實。條件是同一個位置、同樣的文字在 3 頁以上出現。帶頁碼的不問 model。不帶頁碼的只在第一次出現的頁問。
- 句首與括號裡的元素代號（`n3`）、自己這一頁的「第 N 頁」由程式去掉。句子的其他部分照舊核對。
- 核對不通過的事實、沒有交代的元素、被略過的正文，在同一次重問裡補上。每頁最多重問一次。重問的回覆同樣要通過核對。
- 正文是標題以外、有 8 個詞以上的元素。一個漢字、一個英文單字、一個數字各算一個詞。
- 0.6.0 起，重問後仍遺失的正文由程式產生一筆事實（D265）。`origin` 是 `program`，引用該元素，內容是主題加上元素的完整原文。model 主動略過的正文不補。

重問後仍沒有解決的，記成下列 check：

| 代碼 | 級別 | 內容 | 處理報告 |
|---|---|---|---|
| `fact_rejected` | warning | 每一筆被丟掉的事實一個，帶整句與原因 | 不影響狀態 |
| `fact_content_skipped` | warning | 每一個 model 兩次都略過的正文一個，帶 model 的理由 | 不影響狀態 |
| `fact_content_lost` | warning | 每一個由程式用原文補上的正文一個。事實可能缺前後文 | 不影響狀態 |
| `no_fact` | error | 一頁沒有任何 model 事實通過核對，也沒有表格的事實。程式補了原文也照記。例外見下面 | `partial`。新版不會自動取代舊版 |
| `input_unaccounted` | warning | 沒有交代的短文字（圖上的標籤），由框架記 | 不影響狀態 |

`no_fact` 有一個例外（D265）：頁上剛好只有一個正文，而且程式已補上它的原文時不記。只有一句話的投影片很常見，漏掉它就是漏一句話。同一張圖的 OCR 與描述都遺失時算兩個正文，所以仍記 `no_fact`。

已知的限制：補上的原文可能缺前後文，例如沒寫是哪一台機台。短的正文（「leak rate 超 spec 64%」）遺失時不補，只有 `input_unaccounted`。元素有一筆事實就算有交代，所以同一個元素少掉的其他事實只有 `fact_rejected`。

## 2. 三個 plugin

### 2.1 `core.cluster.topics`（Cluster）

| 項目 | 內容 |
|---|---|
| 輸入 | `core/unit.fact@0`（預設）。設定 `unit: page` 時改用 `core/unit.page@0` |
| 輸出 | `core/relation@1`，一群一筆。每個輸入的單元都恰好在一個群裡，所以都會發佈（D258）。一般的群至少兩個成員，只有「其他內容」可以只有一個 |
| 做法 | 擬主題（每批一次）→ 合併同義的主題（相似的配對才問）→ 歸類（每批一次）。主題由 LLM 擬與判斷，程式挑配對、挑候選、核對 |
| 主題依什麼分 | 依事實講的對象（產品、機台、系統、問題），不依文件種類、時間或數值種類。一個對象有 3 到 30 個單元時自成一個主題。超過時依面向再分（D238） |
| 擬主題的取樣 | 每個來源最多取 `propose_per_source` 筆，依頁平均抽（小的頁全取，其餘平分，頁內取等距的位置）。歸類仍處理全部的新單元。後面的批看得到前面各批提議的主題。只有一批時，提示說明之後還會加入更多文件，不要把不同的對象併成一個主題（D245） |
| 合併 | 新主題和全部主題（含沿用的舊主題）比對。只有一批時也合併。相似度達到門檻的配對送 LLM 判斷是否同一件事。重複做到沒有相似的配對，最多 `merge_rounds` 輪，到上限時記 warning `merge_rounds_reached`。每輪一個主題最多和 5 個主題比。併後保留排序在前的名稱與說明（舊主題在前）。兩個名稱都有代號、而且沒有相同的代號時，不送判斷 |
| 相似度 | 有 `ctx.embed` 時用「名稱：說明」的 embedding 的 cosine（`merge_similarity`）。沒有時用字元 2-gram 的 Jaccard（`merge_similarity_ngram`）。有 `ctx.embed` 而呼叫失敗時，錯誤往上傳（D244）。服務中斷時，平台先等服務恢復，超過約 5 分鐘時單位維持待處理，補完之前不能發佈（D247、D253）。其他錯誤讓這個單位記為失敗 |
| 重整 | 沿用的群中單一來源主題的比例超過 `reorg_single_source_ratio` 時，舊主題之間也比對並合併。被併掉的舊主題的單元移到合併後的主題，記 info `topics_reorganized`。只在有新單元的執行發生 |
| 兩層歸類 | 整份主題清單放不進 `prompt_chars`、而且有 `ctx.embed` 時，每個單元取 cosine 最高的 `assign_candidates` 個主題當候選，提示只列這一批的候選。擬主題的「現有主題」也只列和這一批最相近、放得下的主題。沒有 `ctx.embed` 時照舊送整份清單 |
| 同時送出 | 歸類的各批用 `ctx.map` 同時送出，上限是 `KMP_WORKERS`（預設 4）（D261）。程式先算完全部的候選與分批，再送出。結果依批的順序合併，所以輸出和逐批送出相同。擬主題與合併仍逐批送出，因為擬主題的後一批要看前一批的提議 |
| 程式核對 | 每個單元恰好出現一次、主題代號存在。不通過時附上問題重問一次。仍不通過的單元是歸類失敗。回覆不是合格的 JSON（常見原因是被截斷）、而且一批有 8 個以上的單元時，切成兩半各問一次 |
| 沒有主題的單元 | 放進固定的群「其他內容」。有三種情況：LLM 說都不合適。主題只有它一個成員（含舊群刪到只剩一個）。歸類失敗。這個群不沿用，也不列給 LLM。下次執行時重新分。LLM 或舊群的名稱正規化後和「其他內容」相同時，不當成主題 |
| 歸類失敗 | 單元核對兩次都不通過，或提示太長沒有送出。單元放進「其他內容」，照樣發佈。每個單元各記一筆 warning `unit_not_grouped`，detail 寫原因。另記一筆 warning `units_not_grouped`，寫出「幾筆事實中有幾筆歸類失敗」。LLM 說都不合適不是失敗，沒有 warning。處理報告在受影響的檔寫出歸類失敗的筆數。檔的狀態不變，也不擋新版取代舊版。Cluster 重跑、歸類成功後就消失 |
| 整批的 check | `prompt_too_long` 與 `reply_invalid` 的 target 是 `cluster`。它們和個別的檔無關，所以不在處理報告，只在 Cluster 的執行紀錄（`show.py`） |
| 沿用 `prev` | id 沒變的單元（id 是內容的雜湊）留在原群，不再問 model。只問新的、改過的、上次在「其他內容」的單元。例外是重整、暫定的主題與失去成員的主題（下兩列）。成員來自兩個以上來源的主題不會再拆開，所以文件加入的順序仍可能影響結果。只有一批時（通常是第一份文件），Prompt 說明之後還會加入更多文件（D245）。建議第一次就上傳多份文件 |
| 暫定的主題 | 成員只來自一個來源的主題是暫定的（D259）。別的來源帶來新單元時，程式為每個新單元找最相近的一個暫定成員。相似度達到門檻時，那個成員的主題不沿用。它的成員和新單元一起重新擬主題、合併、歸類，舊名稱不列給 LLM。有 `ctx.embed` 時比單元文字的 cosine（`provisional_similarity`）。沒有時比字元 2-gram 的 Jaccard（`provisional_similarity_ngram`）。新單元都不相近，或沒有新單元時，照舊沿用。重試「其他內容」的單元不算有新單元 |
| 失去成員的主題 | 上一次的成員不在這次的輸入時，例如文件被取代或移除（D260），`note` 不沿用，提示只有名稱。名稱含有現有成員沒有的數字或代號時（`kmp.reading.unsupported`），名稱也不沿用。它的成員重新擬主題、合併、歸類，舊名稱不列給 LLM，記 info `outdated_label_regrouped`。成員全部消失時，代號改和還沒有群的單元核對，數字一律算沒有依據。沒有失去成員的主題照舊沿用 |
| 群的鍵 | `label`。名稱正規化（NFKC、小寫、去掉空白）後相同的主題視為同一個，保留排序在前的寫法 |
| `origin` | 這次執行問過 model 時是 `model`。全部沿用上一次的群時是 `program` |

提示詞固定排序，`temperature` 為 0。同樣的輸入命中 gateway 的快取。取樣、配對、候選都是確定性的：embedding 的分數取到小數第 6 位，同分時依主題的固定順序。分數用 `numpy` 成批算。離進位邊界太近的值用逐項相加的公式重算，所以分數和 0.8.0 完全相同（D261）。每次執行另記幾筆 info：

- `model_calls`：各步驟的呼叫數、重問數、提示字數的最大值與中位數。
- `topic_sources`：每個主題的來源數的分布。
- `single_source_topics`：單一來源主題的比例。
- `propose_share`：各來源佔擬主題批次的比例。
- `provisional_regrouped`：這次重新分的暫定主題數與單元數。沒有重新分時不記。
- `outdated_label_regrouped`：這次因名稱過時而不沿用的主題數，與重新分的單元數。沒有時不記。

embedding 一律在同一步的 LLM 呼叫之前取。最後一次呼叫是 LLM，所以平台記在 producer 的 model 是 LLM。

### 2.2 `core.synthesize.topics`（Synthesize）

| 項目 | 內容 |
|---|---|
| 輸入 | `core/relation@1` 與它的成員單元 |
| 輸出 | `core/knowledge.insight@0`，一句一筆 |
| 種類 | `summary`（這個主題講了什麼，一群最多一筆）、`point`（一個重點）、`conflict`（不同出處互相矛盾，只標出、不判斷誰對） |
| `support` | 只放引用的事實。所屬的群以 `payload.topic` 表示 |
| 主題的文字 | 提示只有群的 `label`，不含 `note`（D260）。`note` 可能寫著舊文件的說法，核對只看數字與代號，擋不下其他文字 |
| 程式核對 | 種類合法。引用的代號存在於這一批。陳述與 note 的數字與代號出自引用的事實（`kmp.reading.unsupported`）。依據只有引用的事實的文字，不含主題名稱與出處字串。陳述提到引用事實自己的頁或行（「第 7 頁的表格」）時，先去掉這段再核對。估讀值的規則也適用：事實寫「≈45%」時，知識要寫「約」或「≈」。conflict 至少引用兩筆，且出處（來源、頁）不同。值只差在圖表的估讀誤差（5% 以內）時不算 conflict。summary 最多一筆。每筆事實不是被引用就是列入 `dropped` |
| 什麼算 conflict | 對象、量、時間、種類都相同，值卻不同（D239）。實際值與規格不同、不同時間的值不同，都不是 conflict |
| 截斷 | 回覆不是合格的 JSON、而且一批有 8 筆以上的事實時，切成兩半各問一次。`model_calls` 記錄切了幾次 |
| 相同的事實 | 正規化後文字相同的事實併成一個代號，出處列出全部來源（例「〔文件 A 第 1 頁；文件 B 第 3 頁〕」）。引用它的知識的 `support` 有每一筆 |
| 跨批的 conflict | 一群要分成多批時，先依事實裡的第一個代號排序再切批。各批處理完後，程式找候選配對：來源不同、含同一個代號、遮住數字後字元 2-gram Jaccard 不低於 `conflict_similarity`、數值不同、落在不同批。每對問 LLM 一次，最多 `conflict_pairs_max` 對，超過時記 info `conflict_pairs_truncated` |
| 程式彙整 | 同一種紀錄或表格列達到 `series_min` 筆時，程式寫一筆 `point`（`origin: program`）。見下面的「程式彙整」 |
| `derived` | 知識的 `derived` 是引用事實的 `derived` 的聯集（見 3.2 節） |
| 不通過 | 附上問題重問一次。仍不通過的陳述丟棄，記 warning `insight_rejected` |
| 重問後的合併 | 以第二次的回覆為底（D262）。第一次通過、第二次沒有再講的句子留著，排在後面。文字相同的句子合成一句（D265）。見下面的「重問後的合併」 |
| 交代 | 不屬於任何群的單元、群的 relation 本身列入捨棄清單 |

#### 重問後的合併（D262、D265）

重問的提示要求輸出完整的 JSON，但 LLM 有時只寫修好的句子。程式用下面的規則判斷第一次通過的句子是否已經再講過。沒有再講過的句子留著。

- `point` 與 `conflict`：同一種類、陳述與 note 的文字都相同的兩句，合成一句。文字用第二次的，引用取聯集，第二次的順序在前。比對時不看空白、大小寫、全形半形與日期的寫法。
- `point`：它引用的每個代號，都被第二次通過的 `point` 引用過，可以分在多句。它的陳述與 note 的數值，都在那些 `point` 裡。兩個條件都成立才算再講過。
- `conflict`：第二次有一句通過的 `conflict`，引用了它全部的代號。第二次把它改寫成 `point` 時，第一次的 `conflict` 仍留著。
- `summary`：第二次有通過的 `summary` 時用第二次的，否則留第一次的。

略過的事實合併兩次的回覆，原因以第二次為準。有句子引用的事實不算略過。`insight_rejected` 只記第二次不通過的句子。重問沒有合格的回覆時，留第一次的結果。

`point` 只比代號與數值，不比文字。兩句引用相同的事實、數值也相同時，程式當成同一件事，即使意思不同。日期先統一寫法再比，所以 2026-10-09 與 2026/10/09 相同（D265）。輸出的文字不改。其他數值的寫法不同時，兩句都會留下。

#### 程式彙整（D248、D249）

大表的列與週期性的紀錄，LLM 會一筆寫一個 `point`。程式把它們彙整成一筆。規則在 `kmp.series`。

一個序列是同一個主題裡，除了時間、鍵與量的數字之外，文字完全相同的事實。一個序列至少 `series_min` 筆，而且至少有一個量。每筆還要有時間、序數（第 N 次）或鍵。鍵是表格裡每列都不同的代號。

- `statement` 寫筆數、表格的列範圍、時間或鍵的範圍、每個量的最小與最大、單位。「〔40 至 45〕」是最小到最大。數字照原文的寫法。
- `note` 在 50 筆以內逐筆列出原值。超過 50 筆時，列出最小值與最大值各在哪一筆。
- `support` 是全部的原始事實。主題頁的依據或它的 CSV 附件有每一筆。
- 彙整的事實不送 LLM。其餘的事實照舊送 LLM。
- 不寫平均、最近值與趨勢。

下列事實不彙整，原樣送 LLM：

- 單位不同，或同一欄的寫法混雜（文字、科學記號、千分位、前面補零）。
- 沒有量，或沒有時間、序數與鍵。
- 估讀值。
- 同一對象、同一時間、同一個量有不同的值。兩筆都不彙整。
- 多寫了別的內容，例如警報、停機、處置。程式比對的是文字是否相同，沒有關鍵字清單。

例外的內容有兩個保底：

- 和某個序列同一張表、或寫法相近，卻沒有進入序列的事實：LLM 沒有把它寫進 `point` 或 `conflict` 時，程式照原文寫成一筆 `point`。
- 離四分位數超過 3 倍四分位距的值：它計入範圍，程式另外照原文寫成一筆 `point`。

序列裡的事實仍是跨批 conflict 的候選。序列外的每筆事實，對每個序列只取最接近的一筆來問。

限制：

- 保底只看同一個主題。Densify 把例外拆成單獨的事實，Cluster 又放進別的主題時，由那個主題的 LLM 決定要不要寫。
- 對象只認代號（英文字母加數字）。以名稱為鍵的表不彙整。
- 同一個量有兩種寫法時（「進食」與「的進食量為」），分成兩個序列。
- 一句話裡同一個子句有兩個數字時（由 85 降到 80）不彙整。
- 值相同、寫法相同的例外沒有辦法辨認。例如某一列本來就不該是「正常」，但原文寫「正常」。
- 每列各說一件事的資料（不同對象各一筆）不彙整。
- 超過 50 筆的彙整不逐筆列值。單筆的值用 `search` 查，或看依據的 CSV 附件。
- LLM 改寫得多時，保底可能重複寫一筆意思相同的 `point`。
- 一筆彙整最多 2,000 筆事實。超過時切成幾筆。

### 2.3 `core.compose.knowledge`（Compose）

| 部件 | 型別 | 紀錄 |
|---|---|---|
| `topics` | graph | 一群一點：`key` 是 `label`，`kind` 是 `topic`，`props` 是 `title`、`description`（這個群的 `summary`，沒有時不寫）、`members`（成員數）、`review`（`none`） |
| `insights` | retrieval（`part: insights`） | 一句知識一段。`refs` 指到該群的點。文字的第一行是「# 摘要（模型綜合，未經審核）」這類標題。`origin` 是 `program` 時寫「程式彙整，未經審核」 |
| `evidence` | retrieval（`part: evidence`） | 群裡的每個單元一段。`refs` 指到該群的點 |

知識的 `derived` 含 `figure` 或 `chart_estimate` 時，標題另加「（含圖片判讀的數字）」。只含 `ocr` 時加「（含 OCR 讀取的文字）」。

`description` 的規則（D260）：

- 它是同一個群的 `summary`，後面加上和標題相同的標示。這個點的 `support` 另外列出 `summary`。
- 沒有 `summary` 時不寫 `description`。例如 Synthesize 關閉或失敗、`summary` 沒有通過核對、句子太長。
- 不發佈群的 `note`。程式沒有核對它，它可能寫著已被取代或移除的文件的內容。

`evidence` 讓 Synthesize 失敗或被關閉時，主題頁仍列出依據。

Synthesize 失敗時，平台留著它上一次的知識。知識引用的單元已經不在時，這個 plugin 不發佈那一句，並記 warning `knowledge_outdated`（D260）。

平台加工時把這些部件轉成 OKF 頁與檢索段落，不用設定。規則見 [`generic-okf-compose.md`](generic-okf-compose.md) 與 [`generic-rag-compose.md`](generic-rag-compose.md)。

`okf_bundle` 的主題頁：

- 路徑是 `topics/topic/<label>.md`。
- 開頭是點的欄位表（含 `review | none`）。
- 「段落」一節先列 `insights`，再列 `evidence`。同一部件內依紀錄的 id 排序。
- 每段帶來源註腳。知識的註腳只到它引用的頁。
- 一頁的段落超過 50 段時，完整清單寫進 CSV 附件（D191）。

## 3. 三份契約

換掉 Cluster、Synthesize，或自己寫讀這些紀錄的 Compose 時，遵守這三份契約。前兩份的 schema 在 `kmp.types.SCHEMAS`，框架在提交前驗證。

### 3.1 群組：`core/relation@1`

```jsonc
{ "origin": "model",            // 必填：model、program 等（A1 第 2 節）
  "kind": "related",            // same、related、conflict、supersede 之一。分群只用 related
  "members": ["…/u-1a2b", "…/u-3c4d"],   // 單元的 id。related 至少一個，其他三種至少兩個
  "label": "腔體漏率",           // 主題名稱，project 內唯一。也是主題頁的檔名
  "note": "腔體漏率的量測與異常" }   // 一句範圍說明。只給 Cluster 用，不發佈，也不送進 Synthesize（D260）
```

`support` 就是成員。一個單元至多屬於一群。

知識 Compose 只發佈群的成員。單元不在任何群裡時，取用方查不到它。換掉 Cluster 時，要讓每個單元都在某個群裡。沒有主題的單元可以放進一個固定的群，內建的 Cluster 用「其他內容」（D258）。

Cluster plugin 的 check 要出現在處理報告時，`target` 寫單元的 id，級別用 warning 或 error。平台依單元找到檔，依代碼合計筆數。報告會發佈給取用方，所以不顯示 check 的 `detail`。要說明代碼的意思時，在 manifest 寫 `check_notes`，每個代碼一句固定的文字，不可以含文件的內容：

```yaml
check_notes:
  unit_not_grouped: 歸類失敗，還沒有真正分類。內容放在「其他內容」，照樣發佈。下次分群時重新分
```

沒有寫時，報告只說意義見 plugin 的說明。`target` 不是現在有效的檔的單元時，報告不顯示。

### 3.2 知識：`core/knowledge.insight@0`

```jsonc
{ "origin": "model",
  "kind": "point",              // summary、point、conflict 之一
  "statement": "一句完整的陳述",
  "topic": "腔體漏率",           // 所屬群的 label
  "note": "conflict 時說明各方說法",   // 選填
  "derived": ["figure", "chart_estimate"] }   // 選填：引用事實的取得方式的聯集
```

`support` 是引用的單元。數字與代號要出自它們。`support` 只能指到知識 Compose 讀得到的紀錄（群、`core/unit.fact@0`、`core/unit.page@0`）。指到其他紀錄的知識不發佈（D260）。

`derived` 也出現在事實（`core/unit.fact@0`）上，由 `core.densify.facts` 寫入，值是下列的集合，沒有時不寫這個欄位：

- `ocr`：事實引用了 OCR 讀出的 node（圖片的 OCR、影像中的表格、掃描頁）。
- `figure`：事實引用了圖片描述。
- `chart_estimate`：引用的圖片描述裡有「≈」的數值。

原生的文字、表格與 chart 沒有 `derived`。

### 3.3 知識 Compose 的部件

部件名 `topics`、`insights`、`evidence`，`part` 標籤 `insights`、`evidence`，點的 `kind` 是 `topic`，成品名 `<project>/knowledge`。改了任何一個，取用方的連結與查法就會變。

## 4. 設定

| Plugin | 鍵 | 預設 | 說明 |
|---|---|---|---|
| `core.cluster.topics` | `unit` | `fact` | 分群的對象：`fact` 或 `page` |
| | `model`、`max_tokens` | 見 `defaults.yaml` | 只能用 manifest 列出的 model |
| | `batch_chars` | 12000 | 一批單元或主題提議的字數上限 |
| | `prompt_chars` | 40000 | 一次呼叫整個提示的上限 |
| | `propose_per_source` | 200 | 擬主題時每個來源最多取幾筆。量測見 [第 9 階段的實驗](../experiments/general-pipeline-stage9.md) |
| | `merge_similarity`、`merge_similarity_ngram` | 0.7、0.1 | 合併的門檻：embedding cosine、字元 2-gram Jaccard。依同義名稱的實測選定（D238） |
| | `merge_rounds` | 5 | 合併最多幾輪 |
| | `assign_candidates` | 20 | 兩層歸類的候選數 |
| | `reorg_single_source_ratio` | 0.5 | 重整的門檻。量測時沒有觸發過，所以仍沒有依據 |
| | `provisional_similarity`、`provisional_similarity_ngram` | 0.6、0.1 | 重新分暫定主題的門檻：新單元和成員的 embedding cosine、字元 2-gram Jaccard（D259）。依合成資料選定 |
| | `propose.prompt`、`merge.prompt`、`assign.prompt` | 見 `defaults.yaml` | 可用 `{topics}`、`{units}`、`{proposals}`。`merge.prompt` 的 `{proposals}` 是主題配對 |
| `core.synthesize.topics` | `model`、`max_tokens`、`batch_chars`、`prompt_chars` | 同上 | |
| | `series_min` | 5 | 同一種紀錄達到幾筆時由程式彙整。0 是不彙整（D248） |
| | `conflict_similarity`、`conflict_pairs_max` | 0.1、50 | 跨批 conflict 候選的門檻與每個主題的上限。依實測選定（D239） |
| | `prompt`、`summary.prompt`、`conflict.prompt` | 見 `defaults.yaml` | 可用 `{topic}`、`{kinds}`、`{facts}`、`{statements}`。`conflict.prompt` 的 `{facts}` 是兩筆事實 |
| `core.compose.knowledge` | （無） | | 部件名是契約，不由設定改變 |
| `core.extract.sheet` | `list_max_rows`、`max_cols`、`on_limit` | 200000、256、`reject` | 超過時拒收，或 `truncate` 只讀前面並在頁上、表說明、表卡寫明 |
| | `layout_overrides` | `[]` | 依檔名（與 sheet 名稱）指定清單或報表 |
| `core.densify.facts` | `sample_rows`、`top_values`、`long_text_chars` | 3、3、30 | 表說明的樣本列數、最常見的值的個數、逐列產生事實的文字長度 |
| `core.compose.sheets` | `sample_rows`、`top_values` | 3、3 | 表卡的樣本列數、最常見的值的個數 |

輸出的格式、知識的種類與程式核對寫在程式裡，設定改不了（D122）。

## 5. 上下文長度

需求方問過：「這樣 context 會爆炸嗎」。答案：每次呼叫的大小有上限，大的群分批處理。

| 呼叫 | 送出的內容 | 上限 |
|---|---|---|
| 擬主題 | 提示詞、現有的主題清單、一批取樣的單元 | 一批 `batch_chars`。主題清單放不進 `prompt_chars` 時，有 `ctx.embed` 就只列最相近、放得下的主題 |
| 合併主題 | 提示詞、一批主題配對 | 一批 `batch_chars` |
| 歸類 | 提示詞、全部主題清單、一批單元 | 一批 `batch_chars`。主題清單放不進 `prompt_chars` 時，有 `ctx.embed` 就只列候選，提示放不下時再分小批 |
| 綜合（每批） | 提示詞、主題、一批事實 | 一批 `batch_chars` |
| 跨批配對（多批時） | 提示詞、主題、兩筆事實 | 每對一次，每群最多 `conflict_pairs_max` 次 |
| summary（多批時） | 提示詞、主題、各批通過核對的句子 | 句子合計 `batch_chars` |

1. 送出前估計。兩個 plugin 都在送出前算整個提示的字數。超過 `prompt_chars` 時不送出，記 warning `prompt_too_long`。
2. 上限的依據。預設 model 的上下文約 200k token。中文一字約一個 token（推估）。40,000 字加上回覆的 `max_tokens` 遠低於上限。`batch_chars` 沿用原型 KE 的 12,000 字。
3. 單一單元太長。送出的文字截到 `batch_chars`，記 warning `unit_clipped`。support 仍指向它。
4. 切批。事實依固定順序依序裝滿：加入的時間（`version.at`）、來源、頁、id。一群要分成多批時，先依事實裡的第一個代號排序。同樣的輸入得到同樣的批。
5. 大的群。一群超過一批時，每批各自產生 point 與 conflict，各自核對，引用只能指向該批。summary 由各批的句子產生。它的 support 是那些句子引用的事實的聯集，數字與代號也以聯集核對。
6. 新增事實。只有一批的群：新的事實排在最後，重問那一批。多批的群：沒有代號的新事實排在最後，有代號的插在同一個代號的位置，插入點之後的批重問，前面的批命中快取。另外重問 summary 與新出現的跨批配對。群由一批變成兩批以上時，允許的種類少了 summary，順序也改成依代號，所有批都重問一次。
7. 分群的批。Cluster 的擬主題、合併、歸類都分批。
8. 規模（假的 model 與假的 embedding，`tests/test_knowledge.py`）：800 個沿用的主題（整份清單約 4.2 萬字）加 40 筆新事實，每次提示都不超過 40,000 字，沒有被略過的批。一份 3,000 筆的大表加 20 份簡報與 5 張影像，大表佔擬主題批次的 24.5%。

已知的限制：

- 跨批的衝突：只找含同一個代號、遮住數字後文字相近的配對。沒有代號、或寫法差很多的矛盾仍可能偵測不到。同一個來源內的矛盾不找。
- 數值對但關係錯的陳述：方向相反（「由 95% 降到 93%」寫成「由 93% 降到 95%」）、中文數字（「三倍」對「兩倍」）、比較與加總錯誤仍會通過核對。這次不做第二層核對，要先在伺服器量測（design 第 13 節）。
- 頁碼的引用：陳述寫「第 N 頁」「第 N 行」時，只在 N 是引用事實自己的頁或行時去掉再核對。其他寫法（「p.7」「slide 7」）會被當成數字核對，可能被誤擋。
- 主題清單太長而沒有 `ctx.embed`：歸類照舊送整份清單，超過 `prompt_chars` 時那一批不送出，那些單元這次放進「其他內容」。依預設值推估約 600 個主題到上限（每個主題約 40 字，推估）。
- 重整與兩層歸類的比對是兩兩比對：800 個主題重整時約 32 萬對，主題上萬時要改成向量索引。
- 名稱裡過時的說法：主題失去成員時，程式只核對名稱裡的數字與代號。人名、「由值班長核准」這類說法可能留在名稱（D260）。沒有失去成員的主題不核對。它的名稱若提到別的主題的舊數值，會留著。
- summary 的輸入太長：各批的句子合計超過 `batch_chars` 時不產生 summary，記 warning `summary_skipped`。升級路徑：句子也分批，逐層綜合到剩一句。
- `version.at` 在單元換 rev 時會改變，順序可能跟著變，那時批也會變。

既有 project 重跑時（general-pipeline-formats 第 7 階段）：

| Plugin | 版本 | 提示不變、命中快取 | 重新花費 |
|---|---|---|---|
| `core.densify.facts` | 0.2.0 → 0.3.0 | 全部。提示詞沒有改 | 無。引用 OCR 或圖片描述的事實多了 `derived`，id 改變 |
| `core.densify.facts` | 0.4.0 → 0.5.0 | 無。提示詞改了 | 每頁重問，另加最多一次重問。事實的 id 改變，下游跟著重做 |
| `core.cluster.topics` | 0.1.0 → 0.2.0 | 沒有新單元時不呼叫 model，群原樣輸出 | id 改變的事實（上一列）是新單元，重問擬主題與歸類。合併的提示是新的格式。來源超過 200 筆新事實時擬主題的批改變 |
| `core.synthesize.topics` | 0.2.0 → 0.3.0 | 只有一批的群，而且沒有正規化後相同的事實、引用的事實 id 沒變 | 多批的群（依代號排序）、有相同事實的群、成員 id 改變的群。另加跨批配對的呼叫 |
| `core.compose.knowledge` | 0.1.0 → 0.2.0 | 不呼叫 model | 無 |
| `core.synthesize.topics` | 0.4.0 → 0.5.0 | 沒有序列的群 | 有序列的群：批的內容改變，summary 另外問一次 |
| `core.compose.knowledge` | 0.2.0 → 0.3.0 | 不呼叫 model | 無。程式彙整的知識換標題 |
| `core.cluster.topics` | 0.5.0 → 0.6.0 | 全部。擬主題、合併、歸類的提示沒有改 | 無。之前沒有發佈的單元進到「其他內容」，Synthesize 要綜合這個群。它的說明也換了 |
| `core.cluster.topics` | 0.6.0 → 0.7.0 | 沒有暫定主題重新分的執行。提示詞沒有改 | 重新分的暫定主題：成員重問擬主題與歸類。名稱、說明或成員改變的主題，Synthesize 重問。第一次比對時，暫定主題的成員與新單元要算 embedding |
| `core.cluster.topics` | 0.7.0 → 0.8.0 | 沒有失去成員的主題。提示詞沒有改 | 失去成員的主題：`note` 清空，提示改變。名稱過時的主題，成員重問擬主題與歸類，Synthesize 重問。升版前留下的舊名稱與 `note` 不會因為升版而更正（D260） |
| `core.cluster.topics` | 0.8.0 → 0.9.0 | 全部。提示、快取參數、分批都沒有改 | 無。同樣的回覆與向量得到同樣的群，只有速度改變（D261） |
| `core.synthesize.topics` | 0.5.0 → 0.6.0 | 群的 `note` 是空的時候 | 其他的群全部重問一次：提示不再有 `note`（D260） |
| `core.compose.knowledge` | 0.3.0 → 0.4.0 | 不呼叫 model | 無。`description` 改成 `summary`，主題點的 id 改變 |
| `core.synthesize.topics` | 0.6.0 → 0.7.0 | 批、重問、跨批配對的提示沒有改 | 重問時漏掉句子的主題，多出第一次通過的句子。這種主題有多批或有程式彙整時，`summary` 的提示改變，重問一次。其他主題的內容不變（D262） |
| `core.synthesize.topics` | 0.7.0 → 0.8.0 | 批、重問、跨批配對的提示沒有改 | 重問後有重複句的主題，少掉重複的句子，留下的句子可能多了引用。這種主題有多批或有程式彙整時，`summary` 的提示改變，重問一次。其他主題的內容不變（D265） |
| `core.densify.facts` | 0.5.0 → 0.6.0 | 全部。提示詞沒有改 | Densify 不重問。有遺失正文的文件多出程式補的事實，Cluster 與 Synthesize 要處理它們。其他文件的事實內容不變（D265） |
| `core.extract.table_image` | 0.2.0 → 0.3.0 | 辨識的快取全部有效。它不呼叫 LLM | 之前因一張圖被拒絕而失敗的文件，其他圖的表格會出現，這些頁的事實要重問。被拒絕的圖再送一次。其他文件的表格不變（D262） |
| `core.extract.pdf` | 0.2.0 → 0.3.0 | 版面解析的快取全部有效。它不呼叫 LLM | 100 MB 以內的 PDF 內容不變。超過 100 MB 的 PDF 改為處理失敗（`too_large`），上一次的 Extract 輸出留著，下游不再為它更新（D262） |

後兩列是 Extract 升版。這些文件重跑後，紀錄的 id 與內容不變，但 `rev` 與 `version.at` 改變。引用它們的單元也是。Synthesize 依時間排列事實，所以主題內的順序可能改變。順序改變的主題會重問，知識的寫法可能不同。

- 沿用的群：id 沒變的單元留在原群，名稱不變。例外有三個。第一個是暫定的主題（D259）：只有一個來源、而且別的來源帶來相近的單元時重新分，名稱與說明可能改變，有 info `provisional_regrouped`。第二個是重整：沿用的群中單一來源主題超過一半，而且這次有新單元時，相似的舊主題可能合併，被併掉的主題的名稱消失，有 info `topics_reorganized`。第三個是失去成員的主題（D260）：名稱含有現有成員沒有的數字或代號時重新分，有 info `outdated_label_regrouped`。
- 契約：`core/relation@1` 與 `core/knowledge.insight@0` 的必填欄位不變，`derived` 是選填。部件名 `topics`、`insights`、`evidence` 與主題頁的路徑不變。知識的標題可能多「（含圖片判讀的數字）」或「（含 OCR 讀取的文字）」。

## 6. 未經審核的標示

這一版沒有審核流程（D146 是提案，未實作）。需求方同意發佈未經審核的綜合內容，但每一頁要標明（D201）。

- 主題頁的欄位表有 `review | none`。
- 每段知識的標題寫「模型綜合，未經審核」。程式寫的彙整寫「程式彙整，未經審核」。這段文字也在 `rag_chunks` 的段落裡。
- 發佈時每筆 item 的 `review` 仍是平台既有的 `auto-passed`（A1 3.5 的實作現況）。

## 7. 沒有做的事

- embedding 分群（embedding 只用來挑合併的配對與歸類的候選）、處理單位 `group`、審核流程。
- `same`、`supersede` 關係，主題的合併與拆分，次要主題，實體頁。
- 趨勢與平均。程式彙整只寫筆數與範圍（2.2 節）。
- chunk 帶所屬的主題（`cluster-semantic-groups` 原提案的 3.1）。
- 分群品質的標準答案只有合成語料（`tests/test_knowledge.py`）。真實文件的評分要人標註，評分程式是 `samples/pipeline/score.py`。

## 8. 圖片的成本

預設的 `PLUGINS` 裝了讀圖片的四個 plugin：`core.extract.ocr`、`core.extract.figure_type`、`core.extract.figure`、`core.extract.table_image`。影像檔（png、jpg、jpeg、webp、tif、tiff）的知識只來自它們。它們也讀 pptx、pdf、md 內的圖片，所以這些格式多出下列呼叫。

每張圖片的呼叫：

| Plugin | 呼叫 | 次數 | 不送出的圖片 |
|---|---|---|---|
| `core.extract.ocr` | OCR 服務 | 每張不同的圖片 1 次。gateway 以影像的 sha256 快取，同一張圖只算一次 | 短邊小於 16 px（`min_side`）。單獨上傳的影像的整張 `page_image` |
| `core.extract.figure_type` | 視覺 model | 每張圖片 1 次 | 佔頁面小於 0.3%（`min_area`，單獨上傳的影像不看）。短邊小於 16 px |
| `core.extract.figure` | 視覺 model | 每張分類過的圖片 1 次。描述漏掉 OCR 的字或多寫了數值時重問 1 次。model 回答看不到圖片時最多再問 2 次 | 同上。類型是 `logo`（裝飾圖、圖示）的不描述 |
| `core.extract.table_image` | OCR 服務的表格辨識（不是 model） | 類型是 `table` 的圖片 1 次 | 其他類型 |

pdf 的每一頁另有一張 `page_image`，每頁送 OCR 1 次。預設的 pipeline 沒有讀這份結果的 plugin（Densify 不讀整頁影像的 OCR，整頁解讀 `core.extract.page` 不在預設清單）。

repo 樣本多出的呼叫（以 `core.extract.pptx` 與樣本的 `expected.json` 計算。視覺 model 的描述次數取決於分類的結果，表中是不含重問的上限）：

| 樣本 | 頁數 | 圖片 | OCR | 分類（VLM） | 描述（VLM） |
|---|---|---|---|---|---|
| `sample-01.pptx` | 9 | 2 | 2 | 2 | 最多 2 |
| `sample-02.pptx` | 10 | 19 | 19 | 19 | 最多 19 |
| `sample-02-v2.pptx` | 10 | 19 | 19 | 19 | 最多 19 |
| `sample-03.pptx` | 12 | 13 | 12（2 張相同） | 12（1 張小於 `min_area`） | 最多 12 |
| `sample-04.pptx` | 6 | 4 | 4 | 3（1 張小於 `min_area`） | 最多 3 |
| `sample-pdf-01.pdf` | 5 | 1 | 6（5 頁加 1 張圖） | 1 | 最多 1 |

`sample-02-v2` 與 `sample-02` 的圖片相同時，gateway 的快取命中，不再呼叫。

關掉的方法：

- 圖片分類、圖片描述、貼圖表格是選用的 plugin。在 `PROFILE` 把它們設成 `enabled: False`，再執行 `run.py profile`。例：`"core.extract.figure": {"enabled": False}`。只關圖片描述時，圖片只留 OCR 的文字。只關圖片分類時，每張圖都用 `other` 的提示詞描述。
- OCR 不是選用的 plugin，profile 不能關它（設定時回報「不是選用部件」）。理由：OCR 失敗時描述沒有依據，品質會無聲下降。要完全不讀圖片時，從 `PLUGINS` 拿掉 `extract_ocr`、`extract_figure_type`、`extract_figure`、`extract_table_image`。這時影像檔沒有知識。
- 只想少送小圖時，調高三個 plugin 的 `min_side`，或調高圖片分類與描述的 `min_area`。

沒有設定服務時，`run.py build` 在上傳前停下，印出缺哪一個環境變數、影響哪些檔，結束碼是 1：

- `KMP_OCR_URL`：pdf、影像檔（含 svg）、ppt、含圖片（`ppt/media/`）的 pptx、含 `data:` 圖片的 md 需要它。
- `KMP_GATEWAY_URL`、`KMP_GATEWAY_KEY`：裝了呼叫 model 的 plugin 時，每一種格式都需要它們。

## 9. 驗證

- 單元測試用假的 model（`tests/test_knowledge.py`、`tests/test_platform.py`）。涵蓋：恰好一群、主題存在、重問、沿用 `prev`、引用與數字核對、conflict 的來源條件、交代、分批、Synthesize 失敗時依據仍在、整條通過 `okf.check`。第 7 階段另加：每來源取樣、重複合併與輪數上限、embedding 失敗、800 個主題的兩層歸類、重整、核對依據、估讀值、跨批 conflict、相同事實合併、`derived`。
- 評分：`samples/pipeline/score.py` 有 BCubed、穩定度、單一來源主題的比例（`single_source`）、各來源佔擬主題批次的比例（`propose_share`）、兩次執行的 ARI（`ari`）。`measure.py` 的輸出有 `cluster_metrics`。
- 真實模型的實跑（2026-12-18，3 份合成 PPTX，量測一次）：見 [`../experiments/default-pipeline.md`](../experiments/default-pipeline.md) E5、E6。第一次 181 筆事實分成 9 群，加入第三份後 18 群，舊單元都留在原群。沒有一次呼叫超過字數上限。
- 實跑看到的品質問題（人工觀察一頁）：point 大多一筆事實一句，沒有濃縮。改善方向列在 E5，還沒有做。
