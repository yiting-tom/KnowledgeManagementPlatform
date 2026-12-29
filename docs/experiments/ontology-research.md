# 研究紀錄：ontology 字典與 annotation 的成熟做法

| | |
|---|---|
| 日期 | 研究 2026-12-22。整理成本頁 2026-12-23 |
| 性質 | 文獻與官方文件的研究，不是平台上的量測。另有兩項本機小測試（第 2 節） |
| 狀態 | **這些是研究建議。需求方還沒有逐項決定。** 已定的事只看 `design-notes.html` |
| 對照的提案 | `slides-ontology.html`（2026-12-23 依 D215 更新）、[`../interfaces/ontology-dictionary.md`](../interfaces/ontology-dictionary.md)、[`platform-flow.md`](https://github.com/yiting-tom/KnowledgeManagementPlatform/blob/b7acd51/docs/artifact/platform-flow.md)（舊版） |

## 0. 名詞與標記

名詞：

- ontology：一個領域裡有哪些事、彼此有什麼關係的定義。
- concept：字典裡的一件事，有固定的代號。
- alias：同一個 concept 的一種寫法。
- annotation：記下原文某一段字對到哪個 concept 的紀錄。
- query：向平台查資料的一次請求。
- artifact：pipeline 產出、給取用方讀的資料，有版本。pipeline 是把文件處理成 artifact 的流程。
- part：artifact 的組成部分。
- chunk：可搜尋的一段文字。
- embedding：把文字轉成向量，供向量檢索用。
- publish：平台把 artifact 的一個版本寫進 storage 的動作。
- project：平台上一組資料與 pipeline 設定的單位。
- plugin：pipeline 裡做一件事的程式。
- MCP：Agent 連接平台的標準介面。Agent 是向平台查資料的 AI 程式。
- grant：取用許可。
- 查詢時展開（query expansion）：搜尋時把查詢詞加上 alias，再送去檢索。索引不變。
- 稀疏檢索：以詞比對為主的檢索，例如 BM25。稠密檢索：以向量相似度為主的檢索。混合檢索：兩者一起做，再合併排序。

查證程度的標記。每個說法後面標一個：

- 〔讀了原文〕：研究者讀了該網頁或 PDF。部分長網頁只讀到前段，表格裡註明。
- 〔只看到搜尋摘要〕：研究者沒有讀到原文。引用前要再查證。
- 〔查不到〕：研究者找不到來源。
- 〔本機驗證〕：主 session 在本機用 Python 標準函式庫跑過（第 2 節）。研究報告另有幾項研究者自己的小測試，本頁寫明「研究者實測」。

「我的推論」表示研究者自己的判斷，不是來源的說法。

## 1. 會動到設計的兩件事

### 1.1 向量過濾要用 annotation，而且要用 ARRAY 欄位

提案在 query 時用 concept 過濾 retrieval part。過濾要知道每個 chunk 提到哪些 concept，所以要用到 annotation。研究時的提案是「量過效果再決定做不做 annotation」。這兩件事互相依賴。2026-12-23 的新方向已決定做 ontology 管理（D215），所以這個依賴已經不是阻礙。

過濾的做法要改。提案用 id 清單過濾，上限 1 萬筆。研究的發現：

- Milvus 文件說「幾千筆以內」用 `in` 最簡單。`in` 會把每個成員寫進請求。成員多時，請求可能超過 proxy 的 gRPC 上限（預設 128 MiB）〔讀了原文〕。
- Milvus 的 membership match 能處理更大的集合，但要 v3.0.2 以上〔讀了原文〕。專案用的是 v2.6.27，不能用。
- Milvus 文件沒有寫 `in` 的項目數上限〔查不到〕。1 萬筆 `in` 的延遲數字也查不到〔查不到〕。
- Milvus v2.6.x 支援 ARRAY 欄位，`max_capacity` 是 1 到 4096〔讀了原文〕。`ARRAY_CONTAINS_ANY` 檢查清單裡任一元素是否在陣列裡〔讀了原文〕。ARRAY 的元素可以建 INVERTED 或 BITMAP 索引〔讀了原文〕。

建議：把 concept 代號存進 retrieval part 向量資料的 ARRAY 欄位，用 `ARRAY_CONTAINS_ANY` 過濾，並建 INVERTED 索引。理由：

1. 過濾式的長度只隨展開後的 concept 數變大，不隨符合的 chunk 數變大。
2. 不用截斷，結果完整。
3. 代價：annotation 改變時，要更新向量資料的這個欄位。
4. 限制：每段最多 4096 個 concept。

如果保留 id 清單，建議用過濾範本傳值，不把清單寫進運算式字串。清單超過上限時，回應要寫明「結果被截斷」與截斷前的筆數。上限要在 v2.6.27 上量過再定。

### 1.2「每個起點各取最長」會漏掉內層 concept

提案的比對規則是「每個起點各取最長」。研究者用 Python 3.13.5 實測這個規則。主 session 沒有再驗證這一項：

- 文字是「更換 lid O-ring」。alias 有 `lid O-ring`、`O-ring`、`lid`。
- 結果是 `lid O-ring`（位置 3）與 `O-ring`（位置 7）。
- `lid` 與外層 `lid O-ring` 的起點相同，所以被丟掉。

所以這個規則只留下起點不同的內層 concept。它不是「全部保留」，也不是「只留最外層」。研究查到的工具，預設都不是這個規則。Solr Text Tagger、spaCy EntityRuler、pyahocorasick 的預設是全部保留或去掉內層〔讀了原文〕。

建議二選一：

- 選項 A：全部記下（同 Solr 的 `ALL`）。每筆加一個欄位，標明它是否被另一筆完全包住。query 預設只算最外層。研究者傾向選項 A。
- 選項 B：維持目前規則，在規格寫明「共用起點的內層會被丟掉」。

## 2. 本機驗證的兩個說法

主 session 在 2026-12-23 用本機的 Python 驗證了研究報告的兩個說法：

| 說法 | 結果 | 對設計的影響 |
|---|---|---|
| Python 的 `\bPM\b` 在「PM保養」裡比不中 | 成立。`\b` 依 Unicode 判斷，中文字算 `\w`，所以 `PM` 與「保」之間沒有邊界 | 英數字的邊界要用 `(?<![A-Za-z0-9])` 與 `(?![A-Za-z0-9])`，不能用 `\b` |
| `™` 做 NFKC 正規化後變成 `TM` | 成立 | 用 NFKC 做比對鍵時，`™` 可能誤中 alias `TM` |

## 3. 九個事項

研究分九個事項。每個事項寫成熟做法、來源與對提案的建議。

### 事項 1：先做查詢時展開，量過效果後才決定是否做 annotation

成熟做法：

- Elasticsearch、OpenSearch、Solr 都建議同義詞放在查詢端。改規則不用重建索引，多詞同義詞的位置也正確〔讀了原文〕。
- Elasticsearch 寫明：只有測試顯示收益值得時，才改用索引時同義詞〔讀了原文〕。
- PubMed 兩種都做。查詢端用 ATM 把使用者的詞對到 MeSH。索引端替文獻標上 MeSH〔讀了原文〕。我的推論：查詢端負責對到 concept，索引端負責讓文獻帶 concept，缺一不可。
- 檢索器越強，展開的收益越小，甚至變負（Weller 等人，11 種展開法、12 個資料集、24 個模型）〔讀了原文：摘要頁〕。
- 一份 Dictyostelium 文獻檢索研究（563 題）：BGE-m3 的 MRR@10 從 0.576 升到 0.623。最強的 BGE-Gemma 從 0.694 升到 0.703，信賴區間跨過 0〔讀了原文〕。
- LLM 不熟悉查詢內容或查詢有歧義時，LLM 展開可能使效果變差（Abe 等人）〔讀了原文：摘要頁〕。
- 查詢集的題數：25 題是傳統下限，50 題較好。有研究認為要 150 題〔讀了原文〕。
- BEIR：相關文件只從 BM25 結果裡標記時，會壓低稠密檢索的分數〔讀了原文〕。
- 在領域縮寫、中英混合的混合檢索上，單獨量出字典展開效果的研究〔查不到〕。

對提案的建議：

1. 維持「先做查詢時展開」。
2. 查詢集先做 40 到 50 題。縮寫題、中英混合題、一般題各約三分之一。
3. 用 pooling 標記：合併 BM25 不展開、BM25 加展開、稠密不展開、混合加展開四組的前 20 名。
4. 主指標用 nDCG@10，次指標用 recall@50 與 MRR。用成對 bootstrap 信賴區間。
5. 多義的縮寫在查詢端無法解決，要靠 annotation。

注意：「量過效果再決定做 annotation」已被 2026-12-23 的新方向取代（D215）。量測方式的建議仍可用在第 3 期。

### 事項 2：什麼時候把文字連結到 concept

成熟做法：

- NLM 的目標是引文出現在 PubMed 後 24 小時內完成 MeSH 索引。引文先上線，索引後補〔讀了原文〕。
- PubTator 3.0 每週跑一次管線，結果存在自己的系統〔讀了原文〕。
- Elasticsearch 的 enrich processor 在寫入時連結。Elastic 建議它只用在不常變動的參考資料〔讀了原文〕。
- Microsoft Purview 的分類在掃描時做，掃描與來源系統分開排程〔讀了原文〕。OpenMetadata、DataHub、Collibra 的自動分類也在擷取之後〔只看到搜尋摘要〕。
- Kreps 的重算步驟：保留輸入、新工作寫新表、追上後切換、刪舊表。代價是暫時兩倍儲存〔讀了原文〕。
- Delta Lake 用（`txnAppId`、`txnVersion`）認出重複的寫入〔讀了原文〕。

對提案的建議：

1. 維持「publish 之後獨立做 annotation」。
2. 冪等的鍵改成（part 版本，字典版本，annotation 程式的版本）。程式的版本包含程式與模型。
3. 每次 annotation 寫到新的附表版本，寫完再切換生效的版本。失敗時不切換。

### 事項 3：project 怎麼參考字典

成熟做法：

- npm 的 lockfile 記下確切的相依版本〔讀了原文〕。
- OWL 2 讓匯入端寫版本 IRI，匯入指定版本〔讀了原文〕。
- OMOP 建議每年採用新詞彙表一到兩次，不是每版都跟〔讀了原文〕。
- FHIR 的 `meta.profile` 只是宣告。FHIR 建議直接用 StructureDefinition 驗證，不要只靠標記〔讀了原文〕。
- SKOS 的語意關係只有 broader、narrower、related 一族〔讀了原文〕。提案的 `part_of` 是 SKOS 之外的擴充。

對提案的建議：

1. 設定表要有「釘住的版本」欄位。值是固定版本號或「跟最新版」。
2. 「跟最新版」時，平台每次 annotation 都記下實際用到的版本。
3. 字典 artifact 要明確宣告型別，平台再用形狀檢查驗證。兩者不一致時，平台不把它當字典。
4. 預設要不要改成固定版本，要先問需求方。

### 事項 4：字典換版時重算哪些

成熟做法：

- PubMed 每年的年度處理修改既有引文，讓它們符合新版 MeSH〔讀了原文〕。NLM 通常不用新 concept 回溯重新索引舊引文〔只看到搜尋摘要〕。
- OMOP 的 `invalid_reason` 有 D（刪除）、U（被取代）〔讀了原文〕。
- SNOMED CT 用歷史關聯參考集記下停用元件被誰取代，類型有 REPLACED BY、SAME AS、PARTIALLY EQUIVALENT TO 等〔讀了原文〕。SCTID 停用後不重複使用〔只看到搜尋摘要〕。
- UMLS 的 MRCUI 記錄 CUI 的刪除與合併〔讀了原文〕。CUI 是否保證不重複使用〔查不到〕。
- MeSH 的 `PreviousIndexing` 是自由文字，不是機器可用的取代表〔讀了原文〕。
- 「只重算目前版本、舊版本保留舊標註」的明確案例〔查不到〕。

對提案的建議：

1. 維持「只重算每個 artifact 的目前版本」。
2. 字典加上停用標記與取代關係。取代關係至少分「同義合併」「取代」「拆分成多個」三種。
3. 規定 concept 代號永不重複使用。
4. MCP 查舊版本時，平台用取代表把舊 concept 代號對到目前的字典。

### 事項 5：annotation 存在哪裡

成熟做法：

- W3C Web Annotation 的位置以 Unicode code point 計算，起點包含、終點不含〔讀了原文〕。
- BioC 用位元組計算位移〔讀了原文〕。Java 工具多用 UTF-16〔只看到搜尋摘要〕。
- W3C 與 Hypothesis 同時存位置與原文字串加前後文，原文改動時才能重新定位〔讀了原文〕。
- TensorFlow Text 的正規化同時回傳位移對照表〔讀了原文〕。
- Elasticsearch 的文件層級權限不限制彙總查詢。受限使用者可能從彙總得知無權文件裡的詞〔讀了原文〕。

對提案的建議：

1. 維持「附表跟著 part 版本與權限走」，不做集中索引。
2. 位移單位定為原文（未正規化）的 Unicode code point，起點包含、終點不含。
3. 正規化時保留位移對照表，把位移換回原文。
4. 寫入前核對「原文[起點:終點] 等於原文字串」，不一致就拒絕。
5. 補上出處欄位：annotation 程式的名稱與版本、執行代號、建立時間、方法、信心分數。

### 事項 6：比對規則

成熟做法：

- 重疊比對的預設有三種：保留最長並去掉內層（Solr Text Tagger、spaCy EntityRuler、pyahocorasick 的 `iter_long`）、全部保留（pyahocorasick 的 `iter`、Solr 的 `ALL`）、依分數選（QuickUMLS）〔讀了原文〕。
- MetaMap 預設不替高頻的 1 到 2 字元的字取候選。MetaMap 文件說不用縮寫變體的結果最好〔讀了原文〕。
- Schwartz-Hearst 法找文內的「全名（縮寫）」。論文報告精確率 96%、召回率 82%〔讀了原文〕。
- W3C 字元模型不建議多數網頁應用用相容摺疊（含 NFKC）。理由是它會改變文字的意思〔讀了原文〕。
- FlashText 對 regex 的效能數字〔只看到搜尋摘要〕。中文子字串比對的誤中率〔查不到〕。

對提案的建議：

1. NFKC 加 `casefold()` 只用在比對鍵，不改原文。以「基底字元加組合字元」為單位建位移表。
2. 英數字邊界用明確的字元類別，不用 `\b`（第 2 節）。
3. 「每個起點各取最長」改成選項 A 或寫明選項 B（第 1.2 節）。
4. 去重複的鍵用（段落，起點，終點，concept 代號）。這是研究者的推論。
5. 加短縮寫的防護：短於 3 個字元的 alias 要人工確認。常見字只在大小寫完全相同時比中。用文內定義覆寫。
6. 不做不連續的比對。常見變體列成 alias。
7. 先用標準函式庫的 `re`，用實際的資料量量過時間。太慢時改用 pyahocorasick。

### 事項 7：多義

成熟做法：

- 最常見詞義（MFS）是很難超過的基準〔只看到搜尋摘要〕。主要詞義會隨領域改變〔只看到搜尋摘要〕。
- 臨床縮寫清單：440 個縮寫中 276 個（62.7%）只有一個詞義。83% 的案例有超過 95% 的主要詞義。有機構專屬的詞義〔讀了原文〕。
- 主要詞義超過 90% 時，監督式消歧不比「永遠選主要詞義」好〔只看到搜尋摘要〕。
- scispaCy、QuickUMLS、MetaMap 都保留候選清單，只輸出一個最終結果〔讀了原文〕。
- SKOS 規定一個 concept 在一種語言最多一個 prefLabel。SKOS 沒有禁止兩個 concept 共用 altLabel〔讀了原文：只讀前段〕。
- ISO 25964 與 Z39.19 要同形詞加限定語〔只看到搜尋摘要〕。

對提案的建議：

1. 主要的意思分三層，後面的覆寫前面的：全域預設、依文件類別或來源覆寫、文內全名定義。依 project 覆寫先不做。
2. 允許標成「多義、不預設」。這類 alias 只記候選，不算命中。
3. 候選全部保留，並記下選它的原因。
4. 新增 alias 時檢查：alias 已屬於別的 concept、短於 3 個字元、是常見英文字時，要人工審核。
5. 從語料抽樣約 50 處 `PM`，人工判斷詞義。主要意思的比例低於 90% 時，改成「多義、不預設」或依文件類別覆寫。

### 事項 8：query 時的過濾與展開

成熟做法：

- PubMed 的 MeSH 詞預設包含下位詞，用 `[mh:noexp]` 關掉〔讀了原文〕。
- SNOMED CT 用遞移閉包表，不在查詢時遞迴〔讀了原文〕。OMOP 用 CONCEPT_ANCESTOR 表，記錄最少與最多層數。`defines_ancestry` 決定哪些關係進這張表〔讀了原文〕。
- 沿 part_of 傳遞有已知的反例，例如「腳趾截肢不是腳截肢」〔讀了原文〕。Gene Ontology 不憑直覺沿 part_of 傳遞〔只看到搜尋摘要〕。
- Qdrant、Weaviate、Milvus 都把過濾欄位放在向量同一筆資料裡，並建索引〔讀了原文〕。
- Vespa 建議可信度較低的替代詞給較低權重〔讀了原文〕。
- 階層展開深度的建議值〔查不到〕。遞迴 SQL 與閉包表的切換門檻〔查不到〕。

對提案的建議：

1. 維持預設展開下位、只沿 broader，並提供關閉的參數。
2. 不預設沿 part_of。之後要支援時，在關係型別上加一個欄位，標明可否用於展開。
3. 祖先資料改成預算表（祖先，後代，最少層數，最多層數），字典發佈時重算。字典小時，遞迴 SQL 也可以。
4. 回應列出每個 concept 離原 concept 的層數。加深度參數。
5. 向量過濾改用 ARRAY 欄位（第 1.1 節）。

### 事項 9：權限

成熟做法：

- Purview、Collibra、OpenMetadata 的詞彙表預設全組織可讀。限制時以領域或社群為單位〔讀了原文〕。
- SharePoint 建議在查詢前加權限條件（pre-trimming）。查詢後才修剪會讓計數洩漏資訊〔讀了原文〕。
- Azure AI Search 要求每個 chunk 帶權限資訊〔讀了原文〕。
- Milvus 建議用 database、collection、partition 層級隔離租戶〔讀了原文〕。
- Elasticsearch 讀同義詞集合要管理權限〔讀了原文〕。
- 「回應列出展開的 alias 算不算洩漏字典」〔查不到〕。「用 concept 查詢要有字典的授權」的直接對應規則〔查不到〕。

對提案的建議：

1. 維持字典預設全組織可讀。
2. 敏感詞條放進另一份私有擴充字典，只授權給相關 project。
3. 用 concept 查詢時，要有該 concept 所屬字典的授權。
4. annotation 跟著 part 的權限。權限改變時，annotation 的權限也要跟著更新。
5. 維持不做跨 artifact 的 concept 索引。之後要做時，要在查詢前加權限條件，計數也要在過濾後才算。
6. 回應只列出查詢者有權讀的字典裡的 alias。這條沒有來源，是研究者的判斷。

## 4. 來源

標記同第 0 節。「讀了原文（前段）」表示工具只讀到網頁的前段。

### 4.1 事項 1、8

| 來源 | 網址 | 查證 |
|---|---|---|
| Elasticsearch：Search with synonyms | https://www.elastic.co/docs/solutions/search/full-text/search-with-synonyms | 讀了原文 |
| OpenSearch：Synonym graph token filter | https://docs.opensearch.org/latest/analyzers/token-filters/synonym-graph/ | 讀了原文 |
| Solr 10.1：Filters | https://solr.apache.org/guide/solr/latest/indexing-guide/filters.html | 讀了原文（前段） |
| Vespa：Query Rewriting | https://docs.vespa.ai/en/linguistics/query-rewriting.html.md | 讀了原文 |
| PubMed User Guide | https://pubmed.ncbi.nlm.nih.gov/help/ | 讀了原文（前段） |
| Elastic Search Labs：synonyms in RAG | https://www.elastic.co/search-labs/blog/synonyms-in-rag-genai | 讀了原文 |
| Dictyostelium 文獻檢索基準 | https://arxiv.org/html/2610.03130 | 讀了原文 |
| Weller 等人 | https://arxiv.org/abs/2309.08541 | 讀了原文（摘要頁） |
| Code-Switching IR | https://arxiv.org/abs/2604.17632 | 讀了原文（摘要頁） |
| BEIR 摘要 | https://arxiv.org/abs/2104.08663 | 讀了原文 |
| BEIR 全文 | https://ar5iv.labs.arxiv.org/html/2104.08663 | 讀了原文（前段） |
| 矽偵測器文獻檢索 | https://arxiv.org/pdf/2606.24725 | 只看到搜尋摘要 |
| query2doc | https://arxiv.org/abs/2303.07678 | 讀了原文（摘要頁）。表格數字只看到搜尋摘要 |
| HyDE | https://arxiv.org/abs/2212.10496 | 讀了原文（摘要頁） |
| Jagerman 等人 | https://arxiv.org/abs/2305.03653 | 讀了原文（摘要頁） |
| Abe 等人 | https://arxiv.org/abs/2505.12694 | 讀了原文（摘要頁） |
| Query Expansion 綜述 | https://arxiv.org/html/2509.07794v1 | 讀了原文（前段） |
| Guiver、Mizzaro、Robertson | https://www.staff.city.ac.uk/~sbrp622/papers/FewerTopics.pdf | 讀了原文 |
| Voorhees 與 Buckley 2002 | https://nist.gov/publications/effect-topic-set-size-retrieval-experiment-error | 讀了原文（摘要頁） |
| Webber、Moffat、Zobel 2008 | https://people.eng.unimelb.edu.au/ammoffat/abstracts/wmz08cikm.html | 讀了原文（摘要頁） |
| Sakai 2015 | https://link.springer.com/article/10.1007/s10791-015-9273-z | 只看到搜尋摘要 |
| Stanford IR 教科書 | https://nlp.stanford.edu/IR-book/ | 查不到（連線被拒） |
| SNOMED CT SQL 實務指南 4.7 | https://docs.snomed.org/snomed-ct-practical-guides/snomed-ct-sql-practical-guide/database-design/4.7-enabling-subtype-testing | 讀了原文 |
| SNOMED ECL | https://docs.snomed.org/snomed-ct-specifications/snomed-ct-expression-constraint-language/behaviour-specification-with-examples/6.1-simple-expression-constraints | 只看到搜尋摘要 |
| OMOP CDM 5.4 | https://ohdsi.github.io/CommonDataModel/cdm54.html | 讀了原文 |
| Schulz、Markó、Hahn 2007 | https://pmc.ncbi.nlm.nih.gov/articles/PMC1885809 | 讀了原文 |
| Gene Ontology：Relation composition | https://wiki.geneontology.org/Relation_composition | 只看到搜尋摘要（網頁回 403） |
| Winston、Chaffin、Herrmann 1987 | https://ifaa.unifr.ch/Public/TNAEntryPage/ref/Winston1987.pdf | 只看到搜尋摘要 |
| PostgreSQL 遞迴 CTE 與閉包表的討論 | https://postgresql.org/message-id/CA%2BssMOQrK0S45t%2Bw-CCYKEsQE7-EkBYSuQsp9o2aUyYdm%3DiaOg%40mail.gmail.com | 只看到搜尋摘要 |
| Milvus 發行說明 | https://milvus.io/docs/release_notes.md | 讀了原文（前段） |
| Milvus Membership Match | https://milvus.io/docs/membership-match.md | 讀了原文 |
| Milvus Filtering Explained（舊版） | https://milvus.io/docs/boolean.md | 讀了原文 |
| Zilliz Filter Templating | https://docs.zilliz.com/docs/filtering-templating | 讀了原文 |
| Milvus v2.6.x Filter Templating | https://milvus.io/docs/v2.6.x/filtering-templating.md | 讀了原文 |
| Milvus ARRAY Operators | https://milvus.io/docs/array-operators.md | 讀了原文 |
| Milvus v2.6.x ARRAY 型別 | https://milvus.io/docs/v2.6.x/array_data_type.md | 讀了原文 |
| Milvus Scalar Index | https://milvus.io/docs/scalar_index.md | 讀了原文 |
| Milvus Partition Key | https://milvus.io/docs/use-partition-key.md | 讀了原文 |
| Milvus Filtered Search | https://milvus.io/docs/filtered-search.md | 讀了原文 |
| Milvus Primary-Key Search | https://milvus.io/docs/v2.6.x/primary-key-search.md | 只看到搜尋摘要 |
| Qdrant Filtering | https://qdrant.tech/documentation/concepts/filtering/ | 讀了原文（前段） |
| Qdrant：Vector Search Filtering | https://qdrant.tech/articles/vector-search-filtering/ | 讀了原文 |
| Qdrant：Multitenancy | https://qdrant.tech/documentation/guides/multiple-partitions/ | 讀了原文 |
| Weaviate Filtering | https://docs.weaviate.io/weaviate/concepts/filtering | 讀了原文 |
| pgvector README | https://github.com/pgvector/pgvector | 讀了原文 |

### 4.2 事項 2、3、4、5

| 來源 | 網址 | 查證 |
|---|---|---|
| NLM 技術公報（YEP 相關頁面） | https://www.nlm.nih.gov/pubs/techbull/nd22/nd22_medline_mesh_data_changes_2023.html | 只看到搜尋摘要 |
| NLM：2023 Year-End Processing | https://www.nlm.nih.gov/pubs/techbull/nd22/nd22_medline_pubmed_yep.html | 讀了原文 |
| NLM：Indexing FAQ | https://www.nlm.nih.gov/bsd/indexfaq.html | 讀了原文 |
| NLM：MTIX | https://www.nlm.nih.gov/pubs/techbull/ma24/ma24_mtix.html | 讀了原文 |
| PubTator 3.0 | https://academic.oup.com/nar/article/52/W1/W540/7640526 | 讀了原文（前段） |
| Elastic：Enrich processor | https://www.elastic.co/docs/reference/enrich-processor/enrich-processor | 讀了原文 |
| Elastic：Data enrichment | https://www.elastic.co/docs/manage-data/ingest/transform-enrich/data-enrichment | 讀了原文 |
| Elastic：Execute enrich policy API | https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-enrich-execute-policy | 讀了原文 |
| Elastic：Update by query API | https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-update-by-query | 讀了原文 |
| Microsoft Purview：Scans and ingestion | https://learn.microsoft.com/en-us/purview/concept-scans-and-ingestion | 讀了原文 |
| OpenMetadata：Auto Classification | https://docs.open-metadata.org/latest/how-to-guides/data-governance/classification/auto-classification | 只看到搜尋摘要 |
| DataHub：Business Glossary | https://docs.datahub.com/docs/glossary/business-glossary | 讀了原文 |
| DataHub：Term Propagation | https://docs.datahub.com/docs/automations/glossary-term-propagation | 只看到搜尋摘要 |
| DataHub：AI Term Suggestion | https://docs.datahub.com/docs/automations/ai-term-suggestion | 只看到搜尋摘要 |
| Apache Atlas：Glossary | https://atlas.apache.org/2.0.0/Glossary.html | 讀了原文 |
| Collibra：Automatic Data Classification | https://productresources.collibra.com/docs/collibra/2023.06/Content/Catalog/DataClassification/co_about-data-classification.htm | 只看到搜尋摘要 |
| Kleppmann，DDIA Part III | https://oreilly.com/library/view/designing-data-intensive-applications/9781491903063/part03.html | 只看到搜尋摘要（網頁回 403） |
| Kreps：Questioning the Lambda Architecture | https://www.oreilly.com/radar/questioning-the-lambda-architecture/ | 讀了原文 |
| Delta Lake：idempotent writes | https://docs.delta.io/latest/delta-streaming.html | 讀了原文 |
| npm：package-lock.json | https://docs.npmjs.com/cli/v10/configuring-npm/package-lock-json | 讀了原文 |
| W3C OWL 2 Structural Specification | https://www.w3.org/TR/owl2-syntax/ | 讀了原文（前段） |
| Book of OHDSI：ETL | https://ohdsi.github.io/TheBookOfOhdsi/ExtractTransformLoad.html | 讀了原文 |
| Confluent：Schema Evolution | https://docs.confluent.io/platform/current/schema-registry/fundamentals/schema-evolution.html | 讀了原文（前段） |
| Book of OHDSI：Standardized Vocabularies | https://ohdsi.github.io/TheBookOfOhdsi/StandardizedVocabularies.html | 讀了原文 |
| HL7 FHIR R4：Resource | https://hl7.org/fhir/R4/resource.html | 讀了原文 |
| W3C SKOS Reference | https://www.w3.org/TR/skos-reference/ | 讀了原文（前段） |
| SNOMED CT：Historical Association Reference Sets | https://docs.snomed.org/snomed-ct-specifications/snomed-ct-release-file-specification/reference-set-release-file-specification/5.2-reference-set-types/5.2.1-content-reference-sets/5.2.1.4-association-reference-set/5.2.5.1-historical-association-reference-sets | 讀了原文 |
| SCTID 不重複使用 | https://pmc.ncbi.nlm.nih.gov/articles/PMC5333315 、https://terminology.hl7.org/1.0.0/NamingSystem-v3-snomed-CT.html | 只看到搜尋摘要 |
| SNOMED CT 詞彙表：identifier | https://docs.snomed.org/snomed-international-documents/snomed-ct-glossary/s/snomed-ct-identifier | 讀了原文 |
| UMLS MRCUI | https://nlm.nih.gov/research/umls/implementation_resources/query_diagrams/er7.html | 讀了原文 |
| MeSH XML Data Elements | https://www.nlm.nih.gov/mesh/xml_data_elements.html | 讀了原文 |
| Wikidata Glossary | https://www.wikidata.org/wiki/Wikidata:Glossary | 只看到搜尋摘要 |
| W3C SKOS Primer | https://www.w3.org/TR/skos-primer/ | 讀了原文 |
| DCMI Metadata Terms | https://www.dublincore.org/specifications/dublin-core/dcmi-terms/ | 讀了原文（前段） |
| W3C Web Annotation Data Model | https://www.w3.org/TR/annotation-model/ | 讀了原文（前段） |
| W3C public-annotation 郵件列表 | https://lists.w3.org/Archives/Public/public-annotation/2016Sep/0129.html | 讀了原文 |
| brat standoff format | https://brat.nlplab.org/standoff.html | 讀了原文 |
| BioC DTD | https://www.ncbi.nlm.nih.gov/CBBresearch/Dogan/BioC/BioC.dtd | 讀了原文 |
| PubTator 格式 | https://www.github.com/chanzuckerberg/MedMentions 、https://pmc.ncbi.nlm.nih.gov/articles/PMC6602571 | 只看到搜尋摘要 |
| TEI P5 第 17 章 | https://tei-c.org/release/doc/tei-p5-doc/en/html/SA.html | 讀了原文（前段，未讀到 17.10） |
| Java UTF-16 與 CoreNLP 位移 | https://www.oracle.com/technical-resources/articles/javase/supplementary.html 、https://nlp.stanford.edu/nlp/javadoc/javanlp-3.9.1/edu/stanford/nlp/ling/CoreAnnotations.CharacterOffsetBeginAnnotation.html | 只看到搜尋摘要 |
| TensorFlow Text：normalize_utf8_with_offsets_map | https://www.tensorflow.org/text/api_docs/python/text/normalize_utf8_with_offsets_map | 讀了原文 |
| Unicode UAX #15 | https://unicode.org/reports/tr15/ | 只看到搜尋摘要 |
| Hypothesis：Fuzzy Anchoring | https://web.hypothes.is/blog/fuzzy-anchoring/ | 讀了原文 |
| Elastic：document and field level access | https://www.elastic.co/docs/deploy-manage/users-roles/cluster-or-deployment-auth/controlling-access-at-document-field-level | 讀了原文 |
| SharePoint 2013 custom security trimming | https://learn.microsoft.com/en-us/archive/blogs/security_trimming_in_sharepoint_2013/custom-security-trimming-for-search-in-sharepoint-2013 | 只看到搜尋摘要 |
| Google Cloud Blog 2006 | https://cloud.googleblog.com/2006/12/document-level-security-with-enterprise.html | 只看到搜尋摘要（正文沒有載入） |
| W3C PROV-O | https://www.w3.org/TR/prov-o/ | 讀了原文（前段） |

事項 2 到 5 查不到的項目：OMOP「Concept replaced by」的關係名稱、UMLS CUI 與 Wikidata QID 是否不重複使用、SNOMED CT 的 module 與 edition、Elasticsearch 重跑 enrich policy 對已寫入文件的影響、UIMA 的位移單位、「只重算目前版本」的明確案例、Pipeline 中段與 publish 之後連結的直接比較。ICD 的版本管理沒有查。

### 4.3 事項 6、7、9

讀了原文：

| 來源 | 網址 |
|---|---|
| spaCy EntityRuler | https://spacy.io/api/entityruler |
| spaCy PhraseMatcher | https://spacy.io/api/phrasematcher |
| QuickUMLS | https://github.com/Georgetown-IR-Lab/QuickUMLS |
| FlashText | https://github.com/vi3k6i5/flashtext |
| pyahocorasick | https://pyahocorasick.readthedocs.io/en/latest/ |
| Solr Tagger Handler | https://solr.apache.org/guide/solr/latest/query-guide/tagger-handler.html |
| Elasticsearch synonym_graph | https://www.elastic.co/guide/en/elasticsearch/reference/current/analysis-synonym-graph-tokenfilter.html |
| Elasticsearch percolator | https://www.elastic.co/guide/en/elasticsearch/reference/current/percolator.html |
| Elasticsearch 讀取同義詞集合 API | https://www.elastic.co/guide/en/elasticsearch/reference/current/get-synonyms-set.html |
| Elasticsearch 文件層級安全 | https://www.elastic.co/guide/en/elasticsearch/reference/current/document-level-security.html |
| MetaMap 2016 使用說明 | https://wayback.archive-it.org/7867/20241213190306/https:/lhncbc.nlm.nih.gov/ii/tools/MetaMap/Docs/MM_2016_Usage.pdf |
| Aronson 與 Lang 2010 | https://pmc.ncbi.nlm.nih.gov/articles/PMC2995713/ |
| scispaCy | https://github.com/allenai/scispacy |
| Schwartz 與 Hearst 2003 | https://biotext.ischool.berkeley.edu/papers/psb03.pdf |
| SKOS Reference（前段） | https://www.w3.org/TR/skos-reference/ |
| SKOS Primer | https://www.w3.org/TR/skos-primer/ |
| W3C 郵件列表：同形詞限定語 | https://lists.w3.org/Archives/Public/public-esw-thes/2009Nov/0090.html |
| ISKO 百科 thesaurus | https://www.isko.org/cyclo/thesaurus |
| Moon 等人：臨床縮寫詞義清單 | https://pmc.ncbi.nlm.nih.gov/articles/PMC3932450 |
| Moon、McInnes、Melton 2015 | https://pmc.ncbi.nlm.nih.gov/articles/PMC4330198 |
| Liu、Aronson、Friedman 2002 | https://pmc.ncbi.nlm.nih.gov/articles/PMC2244212/ |
| W3C 字元模型：字串比對（前段） | https://www.w3.org/TR/charmod-norm/ |
| Python 論壇：正規化後的位移 | https://discuss.python.org/t/get-changed-offsets-of-unicode-normalization/14085 |
| SharePoint 自訂安全修剪 | https://learn.microsoft.com/en-us/sharepoint/dev/general-development/custom-security-trimming-for-search-in-sharepoint-server |
| Azure AI Search 安全篩選器 | https://learn.microsoft.com/en-us/azure/search/search-security-trimming-for-azure-search |
| Azure AI Search 文件層級存取控制 | https://learn.microsoft.com/en-us/azure/search/search-document-level-access-overview |
| 企業搜尋安全（Reworked） | https://www.reworked.co/knowledge-findability/managing-enterprise-search-security/ |
| Glean 安全原則 | https://docs.glean.com/security/security-principles |
| Google Cloud Search ACL | https://developers.google.com/workspace/cloud-search/docs/guides/acls |
| Microsoft Purview 詞條管理 | https://learn.microsoft.com/en-us/purview/unified-catalog-glossary-terms-create-manage |
| Collibra 檢視權限 | https://productresources.collibra.com/docs/collibra/2026.02/Content/Responsibilities/ViewPermissions/co_about-view-permissions.htm |
| OpenMetadata 角色與政策 | https://docs.open-metadata.org/v1.12.x/how-to-guides/admin-guide/roles-policies |
| OpenMetadata 使用案例 | https://docs.open-metadata.org/v2.1.x/how-to-guides/admin-guide/roles-policies/use-cases |
| DataHub 業務詞彙表 | https://docs.datahub.com/docs/glossary/business-glossary |
| Milvus 多租戶 | https://milvus.io/docs/multi_tenancy.md |
| Pinecone 多租戶 | https://docs.pinecone.io/guides/index-data/implement-multitenancy |
| Weaviate 多租戶 | https://docs.weaviate.io/weaviate/manage-collections/multi-tenancy |
| OWASP LLM08 | https://genai.owasp.org/llmrisk/llm082025-vector-and-embedding-weaknesses/ |

只看到搜尋摘要：

| 來源 | 網址 |
|---|---|
| FlashText 論文 | https://arxiv.org/abs/1711.00046 |
| FlashText 作者部落格 | https://www.freecodecamp.org/news/regex-was-taking-5-days-flashtext-does-it-in-15-minutes-55f04411025f/ |
| ahocorapy | https://pypi.python.org/pypi/ahocorapy |
| Perl 字典樹 regex 投影片 | https://engineering.purdue.edu/~mark/regex-speedups/t.pdf |
| python-ideas 2013 討論串 | https://mail.python.org/archives/list/python-ideas@python.org/thread/VIAUH54EC2LDZQKTU4UGY5LFR65KDQ2W/ |
| ConceptMapper 使用者指南（網址回 404） | https://uima.apache.org/d/uima-addons-current/ConceptMapper/ConceptMapperAnnotatorUserGuide.html |
| ConceptMapper Jira UIMA-1336 | https://issues.apache.org/jira/browse/UIMA-1336 |
| GENIA 巢狀比例 | https://arxiv.org/pdf/2005.00436 |
| BioNLP 2007 巢狀實體 | https://preview.aclanthology.org/moar-dois/W07-1009.pdf |
| 中文 Suffix Tree 檢索論文 | https://core.ac.uk/download/14933928.pdf |
| Discourse 中日韓監看詞 | https://meta.discourse.org/t/censor-words-should-support-sentence-level-censoring-for-chinese/71288 |
| IK 分析器（阿里雲） | https://help.aliyun.com/en/es/user-guide/use-the-analysis-ik-plug-in |
| IK 分析器實務（華為雲） | https://support.huaweicloud.com/intl/en-us/bestpractice-css/css_07_0013.html |
| UAX #15 | https://unicode.org/reports/tr15/ |
| Unicode 正規化 FAQ | https://www.unicode.org/faq/normalization.html |
| TensorFlow Text 附位移表的正規化 | https://www.tensorflow.org/text/api_docs/python/text/normalize_utf8_with_offsets_map |
| McCarthy 等人 2007 | https://preview.aclanthology.org/fix_video/J07-4005.pdf |
| McCarthy 等人 2004 | https://aclanthology.org/W04-0837/ |
| Refining the MFS baseline 2009 | https://preview.aclanthology.org/fix_video/W09-2403.pdf |
| 實體連結綜述 | https://arxiv.org/pdf/2109.12520 |
| ANSI/NISO Z39.19 | https://groups.niso.org/higherlogic/ws/public/download/6484/Guidelines%20for%20the%20Construction,%20Format,%20and%20Management%20of%20Monolingual%20Controlled%20Vocabularies.pdf |
| ISO 25964（NISO 頁） | https://niso.org/schemas/iso25964 |
| UMLS 授權類別 | https://uts.nlm.nih.gov/uts/license/license-category-help.html |
| MetamorphoSys | https://www.nlm.nih.gov/research/umls/implementation_resources/metamorphosys/help.html |
| Elasticsearch 安全限制 | https://www.elastic.co/guide/en/elasticsearch/reference/current/security-limitations.html |

事項 6、7、9 查不到的項目：graph part 節點屬性的 annotation、分隔符號可有可無的精確率代價、中文子字串比對的誤中率、SKOS 對多個 concept 共用 altLabel 的明文規定、「回應列出展開的 alias 算不算洩漏」、Microsoft Search 的查詢建議是否做權限修剪。

TensorFlow Text 的正規化頁在事項 5 的報告標「讀了原文」，在事項 6 的報告標「只看到搜尋摘要」。兩份報告由不同的研究者寫，本頁照各自的標記保留。
