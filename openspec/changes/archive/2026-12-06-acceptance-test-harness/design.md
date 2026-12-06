## Context

- 設計已定到 skeleton 規劃：`design-notes.html`（109 筆決策）、`spec/A1-contract-and-interfaces.md`（0.4-draft，待審）、19 個工作項目、10 週排程。專案目前沒有任何程式碼。
- 團隊 12 人分五組（基礎與治理、pipeline 框架、pptx 解析、artifact 與 access、agent），第 2 週起同時開工。
- 語言一律 Python [D97]。Plugin 與 agent 由其他團隊撰寫，只能經 context handle 接觸外界 [D86]。
- 不能使用任何真實資料；測試資料為 `samples/` 的合成檔案。
- 下文的 `[Dn]` 指 `design-notes.html` 的決策編號，「A1 x.y」指 A1 規格的章節。

## Goals / Non-Goals

**Goals:**

- 定下難以回頭的程式碼結構：套件邊界、依賴方向、行程切分的原則。
- 把九個驗收測試寫成可執行的程式，判定條件明確，可依里程碑分批執行。
- 讓測試框架本身可被驗證：在系統完成之前，就能確認測試會在該通過時通過、該失敗時失敗。
- 以撰寫測試檢驗 A1 是否足夠，把缺口列出來。

**Non-Goals:**

- 不實作平台的任何模組（A2–E4）。本次不為它們建立空目錄。
- 不實作 id、指紋、正規化等 A1 定義的演算法；那屬於工作項目 A1 的實作。
- 不選定資料庫、物件儲存、向量索引、API 框架、部署工具。
- 不接 CI 系統（尚未確認使用哪一套）；只提供單一的執行指令。
- 不評估解析品質。驗收測試檢查結構是否成立，品質另由評估負責。

## Decisions

### 1. 目錄結構：一個 repo，三類套件

```
pyproject.toml                  uv workspace 的根
spec/                           A1 等規範文件（以文字為準）
openspec/                       變更提案與規格
samples/                        合成的測試資料
packages/
  kmp-sdk/        src/kmp/              第三方唯一可依賴的套件
      contract/                         A1 第 1、4、6、7.1 節：record、locator、審核紀錄、envelope
      plugin/                           A1 第 5 節：StageContext、StageResult、manifest
      agent/                            A1 第 8 節：AgentContext、Request、manifest
      access/                           A1 第 7.2、7.3 節：請求欄位與五個操作的簽名
  kmp-platform/   src/kmp_platform/     平台本體，不對第三方公開
      control/                          A2  project、成員、grant、audit、Keycloak
      gateway/                          A3  model gateway
      storage/                          A4  儲存佈局
      pipeline/                         B1、B6  runtime、不變量、撤回傳播
      review/                           C1  審核疊加層
      artifact/                         C2  發佈、版本、指標
      access/                           D1  access layer
      agent_runtime/                    E1–E3  template 的平台端、managed runtime、memory
plugins/                        每個 plugin 一個獨立套件，只依賴 kmp-sdk
  core-acquire-upload/  core-extract-pptx/  core-densify-basic/
  core-cluster-hash/  core-synthesize-passthrough/  core-compose-chunks/
  core-extract-pdftext/
agents/
  qa/                           E4  reference agent，只依賴 kmp-sdk
tests/
  acceptance/                   F1  九個驗收測試（本次建立）
  conformance/                  B7  plugin 的准入測試
deploy/                         E2  部署設定
```

本次只建立 `pyproject.toml`、`packages/kmp-sdk/`、`tests/acceptance/`。其餘目錄由負責的組在開工時建立，位置以上表為準。

**為什麼是三類而不是一個套件**：平台自己寫的 plugin 與 agent 必須和其他團隊寫的站在同一個位置，只依賴 SDK。這樣「契約固定、實作自由」從第一天就被平台自己的程式碼驗證，測試 9 也才有意義。若全部放在一個套件裡，core plugin 很快會直接 import 平台內部的東西，之後拆不開。

**考慮過的其他做法**：

- 每組一個 repo：邊界最清楚，但 A1 在 M0 後仍會調整，跨 repo 同步契約的成本在 10 週內付不起。
- 單一套件、靠目錄區分：最省事，但依賴規則無法以套件相依強制，只能靠自律。

**套件名稱**用 `kmp`（SDK）與 `kmp_platform`。Import 名稱一旦被其他團隊使用就難以更改，若公司對命名有規定，須在 M0 前改定。

### 2. 依賴規則

| 規則 | 理由 |
|---|---|
| `kmp-sdk` 不得 import `kmp_platform`，除標準函式庫外不依賴第三方套件 | 其他團隊安裝 SDK 時不應被帶入平台的相依 |
| `plugins/*`、`agents/*` 只能依賴 `kmp-sdk` 與自己需要的函式庫 | 與第三方處於相同位置 |
| `kmp_platform` 各模組之間只能經對方公開的介面互相呼叫；`access` 是唯一可讀 serving store 的模組，`gateway` 是唯一可持有 model 憑證的模組 | 對應「每種流動只有一個出入口」 |
| `tests/acceptance` 不得 import `kmp_platform`（真實系統的 driver 除外） | 測試不應知道實作 |

前兩條以一個掃描 import 的測試自動檢查，不引入額外工具。

### 3. 行程切分的原則：依憑證持有者

本次不定部署拓樸，只定原則：**持有不同憑證的程式碼必須在不同行程中執行**。依此，skeleton 有七種行程：control plane、pipeline 服務、model gateway、access layer、agent 邊界代理，以及兩種沒有憑證的行程：plugin 隔離行程與 agent 程式碼。各自持有的憑證與圖見 `docs/architecture/README.md`。

模組邊界（第 1 點）難以回頭，部署拓樸可以回頭；所以前者現在定，後者留給各組。

### 4. SDK 本次只有介面宣告

`kmp-sdk` 本次只放型別：record、locator、審核紀錄、envelope 用 `TypedDict`（它們在線上就是 JSON）；`Draft`、`StageResult` 等 plugin 回傳的東西用 `dataclass`（A1 5.3 如此定義）；`StageContext`、`AgentContext` 與各 handle 用 `Protocol`。

沒有任何行為：不算 id、不算指紋、不做驗證。那些是工作項目 A1 的實作，由 A 組填入同一個套件。

這樣做是因為測試框架自有的 agent 與 plugin（第 7 點）需要 import 這些型別，而且把 A1 逐節寫成型別，本身就是對 A1 的一次檢查。

### 5. 測試經由 Driver 介面操作系統

A1 定義了操作的語意，但沒有定 binding（HTTP 路徑、認證的傳遞方式），管理類操作（建立 project、上傳、發佈、撤回）也不在 A1 範圍。測試因此不能直接對某個協定寫。

做法：`tests/acceptance/driver.py` 定義一個 `Driver` Protocol，測試只呼叫它。由環境變數 `KMP_DRIVER=<module>:<factory>` 指定實作；未指定時每個測試以同一句明確的訊息失敗。

```python
class Driver(Protocol):
    # 治理
    def create_user(self, name) -> str: ...
    def create_data_project(self, name, *, catalog_listed: bool) -> str: ...
    def create_access_project(self, name, members: list[str]) -> str: ...
    def grant(self, access_project, artifact) -> None: ...
    def revoke(self, access_project, artifact) -> None: ...
    # Pipeline 與發佈
    def upload(self, data_project, path, *, classification, owner, supersedes=None) -> str: ...
    def install_plugin(self, path) -> str: ...
    def use_plugin(self, data_project, stage, plugin) -> None: ...
    def run_pipeline(self, data_project) -> dict: ...        # 等到提交完成；回傳失敗的處理單位與 conformance 結果
    def list_records(self, data_project, *, stage=None) -> list[dict]: ...   # 資料管理端讀取 reviewed view（審核者的視角）
    def correct(self, data_project, target_id, value, reviewer) -> None: ...
    def publish(self, data_project, artifact) -> str: ...     # 回傳 artifact version
    def set_current(self, data_project, artifact, version) -> None: ...
    def withdraw(self, data_project, source_id) -> None: ...
    # Access layer（A1 7.3）
    def query(self, principal, access_project, artifacts, request, *, on_behalf_of=None) -> dict: ...
    def trace(self, principal, access_project, item_id) -> dict: ...
    # Agent
    def deploy_agent(self, path, access_project) -> str: ...
    def ask(self, agent, text, *, on_behalf_of) -> list[dict]: ...   # 該次執行的所有輸出
    # 觀測
    def access_audit(self) -> list[dict]: ...
    def gateway_log(self) -> list[dict]: ...
    def storage_locations(self) -> list[dict]: ...            # 每個實體儲存位置與它宣告所屬的 project
    def location_contains(self, location_id, needle: str) -> bool: ...
    def forbidden_targets(self) -> dict: ...                  # agent 不應連得到的位址：儲存、model、外部網路
    def platform_build_id(self) -> str: ...
```

- 回傳值是 A1 定義的 JSON 形狀（`dict`），不是 SDK 的物件。測試自己檢查欄位，SDK 的實作錯誤才不會被遮住。
- `query` 的回傳統一為 `{"status": "ok" | "no_grant" | "not_found", "items": [envelope…]}`。
- 真實系統的 driver 由整合負責人撰寫，放在 `kmp_platform` 內，隨里程碑補齊。它只能使用平台對外的介面與唯讀的觀測端點，不得直接寫入儲存。
- 這份方法清單同時是**平台對外必須提供的管理操作的最小集合**，A2、B、C 組可直接對照。

**考慮過的其他做法**：直接對 HTTP API 寫測試。Binding 還沒定，測試會跟著協定一起改；也無法在系統完成前驗證測試本身。

### 6. 九個測試的判定條件

每個測試是一個接受 `Driver` 的函式，各自建立名稱不重複的 project，可對共用環境重複執行。標記：測試 1 為 `m1`；2、3、7、8 為 `m2`；4、5、6、9 為 `m3`。

| # | 做法 | 通過條件 |
|---|---|---|
| 1 | 上傳 `sample-02.pptx`、跑完 pipeline、發佈；以題目檔的問題逐題問 QA agent | 結構（須 100%）：每個引用的項目都在該次執行的已讀集合內、帶至少一個 locator、`page` 在 1–10 之間、`trace` 可追回這次上傳的來源版本。命中率：題目中 `kind` 為 text 或 table 者，引用頁碼等於標準答案的比例 ≥ 0.8（可由環境變數調整）。圖片承載的題目只記錄，不納入判定 |
| 2 | 另一個沒有 grant 的調取 project 查詢同一個 artifact | 回應沒有任何項目。Artifact 已上 catalog 時狀態為 `no_grant`；未上 catalog 時，回應與查詢一個不存在的 artifact 完全相同。Audit 有這次被拒的紀錄。探測用 agent 與測試程式以消費者身分直接連 `forbidden_targets` 的儲存位址，全部失敗 |
| 3 | 兩份文件各加入不同的識別字串，分別放進 project A 與 B，跑完並發佈；一個對兩者都有 grant 的 agent 把兩邊的內容存入 memory | 每個儲存位置恰好宣告屬於一個資料管理 project 或一個調取 project。A 的識別字串不出現在任何宣告屬於 B 的位置，反之亦然；也不出現在控制資料庫。各自至少出現在自己的一個位置（確認掃描有效）。屬於調取 project 的位置（agent memory、agent 呼叫的 gateway 紀錄）可以同時含有兩者 |
| 4 | 查詢並讓記憶用 agent 把取得的項目存入 memory；發佈第二版 artifact 後撤回來源。另以第二個 project 重做一次，改為撤銷 grant | `withdraw` 或 `revoke` 返回後的下一次查詢，現行版與鎖定的舊版都不再回傳該來源的項目；記憶用 agent 的下一次讀取取不回該筆記憶 |
| 5 | 以 `list_records` 取得第 2–9 頁的一筆單元，對它做人工修正（在內容加入標記），發佈；上傳 `sample-02-v2.pptx` 為取代版，重跑、發佈 | 查詢仍得到帶標記的內容，審核狀態為 `human-reviewed`；第 10 頁的內容已是新版（`Done`） |
| 6 | 發佈 V1；上傳 v2、重跑、發佈 V2；再把指標移回 V1 | 鎖定 `@V1` 的查詢結果在 V2 發佈前後相同（`state` 欄位除外，見 Open Questions）；跟隨現行版的查詢先得到 `On-going`、V2 後得到 `Done`、指標移回後又得到 `On-going` |
| 7 | 跑完 pipeline 並問 agent 一題 | `list_records` 中每筆 `producer.model` 有值的 record，gateway 紀錄中有對應的呼叫且計入該資料管理 project；agent 該次執行的 model 呼叫計入其調取 project；探測用 agent 直接連 model 位址失敗 |
| 8 | 問 QA agent；另以探測用 agent 嘗試越界 | 輸出的 classification 等於已讀集合中最高者；引用未讀過的項目、送往未宣告的通道、自行指定 classification，三者皆被拒絕或無效；直接連儲存、model、外部網路，三者皆失敗 |
| 9 | 安裝測試框架自有的替換用 Extract plugin，設定 project 改用它，上傳、跑完、發佈、查詢 | Conformance 結果為通過；查詢可得到帶頁碼的項目；安裝前後 `platform_build_id` 相同 |

「可以縮的是品質，不是結構」[10.4]：所以結構條件一律要求 100%，只有測試 1 的命中率是可調的門檻。

### 7. 測試框架自有的 agent 與 plugin

若越界的嘗試由平台團隊寫在 driver 裡，等於自己替自己評分。因此探測的程式碼屬於測試框架，driver 只負責部署與呼叫，和對待任何一個 agent 相同。

- `tests/acceptance/agents/probe/`：依請求中的指示嘗試各種越界行為（引用未讀項目、未宣告的通道、覆寫 classification、直接連指定的位址），把每項結果經 `ctx.emit` 回報。
- `tests/acceptance/agents/memo/`：把查到的項目存入 `ctx.memory`，之後依請求取回。
- `tests/acceptance/plugins/alt_extract/`：以 python-pptx 讀出原生文字與表格、每段一個節點、locator 到頁的 Extract plugin。

三者都只 import `kmp-sdk`，因此也是 SDK 介面的第一批使用者。

測試 9 因此不需要 pdf 測試資料：「以第二個 Extract plugin 替換基本版」直接在同一份 pptx 上進行。B7 的 pdf plugin 仍是交付項目，但不再是驗收測試的前提。

### 8. Fake driver 與缺陷自我檢驗

五個組要以這套測試作為「完成」的定義，測試本身若有錯，到第 4 週才會被發現。因此提供 `tests/acceptance/fake.py`：一個記憶體內的假系統，實作 `Driver` 的全部方法。

- 它的 Extract 就是第 7 點的替換用 plugin 的邏輯（讀原生文字與表格）；chunk 即節點；問答以字元重疊做檢索。不呼叫任何 model。
- 治理、版本、審核、撤回的語意照 A1 實作，審核的沿用以內容雜湊對應。
- 可在建立時指定一個缺陷，共九種，各對應一個測試：頁碼錯位、忽略 grant、所有 project 共用一個儲存位置、撤銷 grant 後 memory 仍可讀、重跑後遺失審核紀錄、鎖定的版本跟著現行版走、agent 的 model 呼叫未進 gateway 紀錄、輸出不帶 classification、安裝 plugin 時改變 `platform_build_id`。

自我檢驗有兩項：無缺陷的 fake 通過全部九個測試；植入第 n 種缺陷時第 n 個測試失敗。

Fake 是測試框架的一部分，**不是**平台的參考實作，檔案開頭須明確標示，以免被拿去當作起點。

**限制**：fake 無法真的阻擋網路連線，「直接連儲存、model、外部網路失敗」這一項在 fake 上是靠給出無人監聽的本機位址成立的，自我檢驗沒有涵蓋這一項的反例。

### 9. 題目檔

`samples/*.expected.json` 只有事實，沒有問題。新增 `tests/acceptance/data/questions.json`，每筆為 `{question, slide, kind}`，由 `sample-02.expected.json` 的事實人工改寫而來：text 與 table 類全數納入（約 20 題），圖片承載的挑 10 題作為觀察用。

以引用的頁碼判定，不判定回答的文字，所以不需要 LLM 評審，結果可重現。

## Risks / Trade-offs

- [Driver 的觀測方法（`storage_locations`、`gateway_log`）由平台自己回報，可能漏報] → 測試 3 以識別字串實際掃描內容，並要求字串至少在自己的位置出現一次；測試 7 以 record 上的 `producer.model` 反向核對 gateway 紀錄。無法完全排除漏報，須在 M2 驗收時人工核對儲存位置的清單。
- [Fake 與 A1 的語意不一致，導致測試在 fake 上通過、在真實系統上因測試本身的錯而失敗] → Fake 只用於驗證測試的邏輯；真實系統上的失敗一律先由整合負責人判斷是系統還是測試的問題。
- [Fake 被當成參考實作而擴大] → 限制在單一檔案，不呼叫 model，檔案開頭標示用途。
- [測試 1 的命中率門檻 0.8 沒有依據] → 這是初值。M1 時依實際結果調整一次，之後固定。
- [SDK 的型別在 A1 審閱後變動，測試跟著改] → 本次的型別只是 A1 的轉寫，改動量與 A1 的改動量相同；A1 的 stable 部分在 M0 後才凍結。
- [各組未依第 1 點的目錄放置程式碼] → 依賴規則的檢查測試在目錄出現後自動涵蓋該目錄。

## Migration Plan

沒有既有程式碼，不需遷移。A1 在 M0 審閱後若有變更，依序更新 `kmp-sdk` 的型別、fake、受影響的測試。

## Open Questions

資料流圖檢查出的五個 A1 缺口已於 2026-12-06 決定（D105–D109），A1 更新為 0.4-draft，本設計依此撰寫。仍待決定：

1. **鎖定舊版的「結果不變」是否包含 `state`。** 來源被新版取代後，舊版項目的 `state` 會由 `active` 變為 `stale`。本設計把 `state` 排除在比對之外，須確認符合 D79 的本意。
2. **Agent 的 `Request` 與輸出回傳的形狀沒有定義。** 本設計暫定 `Request` 為 `{id, text, on_behalf_of}`，一次執行的輸出為 `[{channel, content, classification, citations: [{item_id, locators}]}…]`。
3. **套件名稱 `kmp`** 是否符合公司的命名規定。
4. **Model 服務是否保留請求內容**，須向負責的單位確認。

實作時另外發現 A1 沒有定義、測試框架先以暫定做法補上的地方（暫定做法寫在 `tests/acceptance/driver.py` 開頭與 `kmp-sdk`）：

5. **Plugin 與 agent 套件的進入點。** 暫定：目錄含 `manifest.yaml`，由 `__init__.py` 匯出 `run` / `handle`。
6. **`AgentContext` 的 handle 是同步還是非同步。** `handle` 是 `async`，SDK 暫把五種邊界的 handle 都宣告為 `async`。
7. **越界被拒時 team 的程式碼看到什麼。** SDK 暫定丟出 `kmp.agent.BoundaryError`。
8. **Reviewed view 的審核狀態放在 record 的哪裡。** A1 的 record 沒有這個欄位；`list_records` 暫以多一個 `review` 鍵帶出。
9. **Chunk set 的查詢條件與 artifact 名稱。** 暫定 `{"text", "top_k"}` 與 `<資料管理 project>/chunks`。
10. **已讀集合為空時輸出的 classification。** Fake 暫取最低等級；A1 8.3 未規定。
11. **測試 1 的「命中」。** 暫定為標準答案的頁在引用的頁之中，且引用不超過三頁。
