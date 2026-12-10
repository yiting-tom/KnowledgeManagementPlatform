# extract-shared-types Specification

## Purpose
TBD - created by archiving change extract-shared-types. Update Purpose after archive.
## Requirements
### Requirement: Extract 的輸出分為共用層與格式專屬層
Extract 的 node type SHALL 分為兩層。共用層為 `core/node.text`、`core/node.table`、`core/node.picture`、`core/node.chart`、`core/node.container`、`core/node.page_image`、`core/node.ocr`、`core/node.figure_type`、`core/node.figure`、`core/node.structure`。只有某種格式才有的結構 SHALL 使用該格式自己的 namespace，並在產出它的 plugin 的 manifest 中列為階段內部 type。框架 MUST NOT 把階段內部 type 交給其他階段的 plugin。

#### Scenario: 下游讀不到格式專屬的 type
- **WHEN** 一份簡報的 Extract 完成，產出含 `pptx/connector` 的 record
- **THEN** 交給 Densify plugin 的輸入中沒有任何 `pptx/` 的 record

#### Scenario: 其他階段宣告要讀階段內部 type
- **WHEN** 安裝一個 Densify plugin，其 `input_types` 與某個已安裝 plugin 的 `internal_types` 相符
- **THEN** 安裝被拒絕，訊息指出該 type 是哪個 plugin 的階段內部 type

#### Scenario: 格式專屬的結構已轉成共用的關係
- **WHEN** 四個方框以連接線依序相連
- **THEN** 共用層有一筆 `core/node.structure`，`kind` 為 `flow`，下游不需要讀連接線就能得知順序

### Requirement: 共用 type 的 payload 由框架驗證
SDK SHALL 提供每個共用 type 的 payload JSON Schema。框架 SHALL 在提交前以該 schema 驗證 `core/node.*` 的 payload，不符的 record SHALL 記為 error 並不予提交。非 `core/` namespace 的 type MUST NOT 因此被拒絕。

#### Scenario: payload 不符 schema
- **WHEN** 一個 Extract plugin 回傳 `core/node.text` 而 payload 沒有 `text`
- **THEN** 該筆 record 不被提交，檢查結果有一筆 error 指出不符的欄位

#### Scenario: 第三方的 type 不受影響
- **WHEN** 一個 plugin 回傳 `fab/node.recipe@0`
- **THEN** 框架不對它的 payload 做 schema 驗證

### Requirement: 每筆共用 node 標明內容的來源
每筆共用 node 的 payload SHALL 帶 `origin`，值為 `native`、`ocr`、`model` 或 `program`。框架 SHALL 檢查：`native` 的 `support` 指向來源版本；`ocr` 與 `model` 有 gateway 回報的 `producer.model`。不符者 SHALL 記為 error。

#### Scenario: 原生文字與 OCR 文字可以分辨
- **WHEN** 一頁同時有原生文字與圖片上的 OCR 文字
- **THEN** 前者的 `origin` 為 `native`，後者為 `ocr`

#### Scenario: 謊報來源
- **WHEN** 一個沒有呼叫 model 的 plugin 回傳 `origin` 為 `model` 的 node
- **THEN** 該筆 record 記為 error

### Requirement: 位置只記在 locator
共用 node 的 payload MUST NOT 含容器序號、範圍框或格式原生的識別。直接取自來源的 node SHALL 在指向來源版本的 `support` 帶 locator：容器序號必填；容器種類、範圍框、儲存格範圍、閱讀順序、原生識別依格式選填。

#### Scenario: 前面插入一頁不改變後面內容的指紋
- **WHEN** 一份簡報在第 1 頁之前插入一張新投影片後重新 Extract
- **THEN** 原有各頁的文字 node 的指紋與插入前相同

#### Scenario: 原生識別放在 anchor
- **WHEN** 解析簡報中圖形編號為 17 的文字方塊
- **THEN** 該 node 的 locator 的 `anchor` 可辨識出編號 17，payload 中沒有圖形編號

### Requirement: 框架為每筆 record 算出來源位置
框架 SHALL 在提交時為每筆 record 記錄 `lineage.locators`：沿 `support` 走到來源版本所得的 locator。同一來源、同一容器有多個不同區域時 SHALL 收斂為只到容器。`lineage.locators` MUST NOT 計入 id 與指紋。

#### Scenario: 衍生的 node 知道自己在哪一頁
- **WHEN** 一張第 4 頁的圖片產生 OCR node 與描述 node
- **THEN** 兩者的 `lineage.locators` 都指向第 4 頁與該圖片的範圍框，雖然它們的 `support` 指向的是圖片 node

#### Scenario: 下游階段同樣可用
- **WHEN** Densify 產出一筆依據第 2 頁與第 3 頁內容的 record
- **THEN** 其 `lineage.locators` 含這兩頁

### Requirement: 每個容器有一筆 record
解析 plugin SHALL 為每個容器（頁、投影片、工作表）產出一筆 `core/node.container`，帶容器種類、標題或名稱、可見性。沒有容器的檔案 SHALL 產出一筆種類為 `document` 的容器。

#### Scenario: 投影片
- **WHEN** 解析 10 頁的簡報
- **THEN** 產出 10 筆 `core/node.container`，各帶該頁的標題

### Requirement: 文字帶角色與有意義的格式
`core/node.text` SHALL 帶 `role`：`title`、`heading`、`body`、`list_item`、`caption`、`footnote`、`header`、`footer`、`note` 或 `comment`；`heading` 與 `list_item` SHALL 帶 `level`。上標、下標、刪除線 SHALL 一律以區段標記保留。粗體、斜體、底線、文字顏色、螢光標示 SHALL 只在與所在元素的主要樣式不同時保留。段落內的換行 MUST 保留。

#### Scenario: 上標
- **WHEN** 文字為 `10` 加上標的 `-6`
- **THEN** node 的文字為 `10-6`，並有一個區段標記指出 `-6` 是上標

#### Scenario: 整段同樣式不算強調
- **WHEN** 一個文字方塊全部是粗體
- **THEN** 該 node 沒有粗體的區段標記

#### Scenario: 段落內換行
- **WHEN** 一個段落為 `Leak rate`、換行、`8.2 mTorr`
- **THEN** node 的文字在兩者之間有換行，不是 `Leak rate8.2 mTorr`

### Requirement: 表格以一筆 node 表達完整結構
一張表 SHALL 產出一筆 `core/node.table`，帶列數、欄數、表頭列數與儲存格。每個合併區 SHALL 只在起點格出現，並帶所佔的列數與欄數。儲存格 SHALL 帶底色（有設定時）。Node SHALL 另帶整張表的可讀文字，每列的值帶其表頭。

#### Scenario: 合併的表頭
- **WHEN** 表頭的一格橫跨兩欄
- **THEN** 該格的欄數為 2，其下兩欄的值在可讀文字中都帶這個表頭

#### Scenario: 以底色表示狀態
- **WHEN** 一張表的三個儲存格分別為紅、黃、綠底
- **THEN** 這三格各帶對應的顏色名稱

### Requirement: 元素之間的關係用同一個 type
元素之間的關係 SHALL 以 `core/node.structure` 表達，`kind` 為 `flow`、`group`、`contain`、`cell`、`caption_of`、`emphasis`、`order` 或 `section`，成員為已存在的 node。由程式判定者 `origin` 為 `program`，由 model 判定者為 `model`。

#### Scenario: 兩種來源並存
- **WHEN** 一頁的流程由程式依連接線劃出，圖說歸屬由視覺 model 判定
- **THEN** 兩筆都是 `core/node.structure`，`origin` 分別為 `program` 與 `model`

### Requirement: 強調關係可以帶意義
`core/node.structure` 的 `kind` 為 `emphasis` 時 SHALL 可以帶 `meaning`（意義）、`signal`（標示的方式）、`basis`（`legend` 或 `context`）、`evidence`（依據的原文）、`cells`（涵蓋的儲存格）與 `target_text`。帶 `meaning` 時 `basis` SHALL 必填；`basis` 為 `legend` 時 `evidence` SHALL 必填。這些欄位由框架依 schema 驗證。

#### Scenario: 缺少依據
- **WHEN** plugin 提交一筆帶 `meaning` 但沒有 `basis` 的 `emphasis`
- **THEN** 該筆不提交，留下 `payload_schema` 的 error

#### Scenario: 既有的強調關係仍然合格
- **WHEN** 整頁解讀提交一筆只有 `members` 與 `note` 的 `emphasis`
- **THEN** 該筆通過驗證

### Requirement: 範本內容標示且只記一次
每頁重複出現的範本內容（母片、版面配置、頁首頁尾）SHALL 在共用 node 的 payload 帶 `template`，值為定義處：`master`、`layout` 或 `placeholder`（容器上的頁尾、日期、頁碼）。其餘 node MUST NOT 帶 `template`。同一份文件中 type 與 payload 相同的範本 node SHALL 只有一筆，其 `support` 列出讀者看得到它的每一個容器的 locator。範本內容 MUST NOT 因此被丟棄。

#### Scenario: 母片上的機密標示
- **WHEN** 一份 6 頁的簡報，母片上有「機密等級：內部使用」，其中第 6 頁隱藏了背景圖形
- **THEN** 只有一筆含該文字的 `core/node.text`，`template` 為 `master`，`lineage.locators` 的頁為 1 到 5

#### Scenario: 從任一頁查到範本內容
- **WHEN** 查詢第 3 頁適用的範本內容
- **THEN** `lineage.locators` 含第 3 頁、且帶 `template` 的 node 就是答案

#### Scenario: 投影片自己的內容不帶標示
- **WHEN** 一頁有標題與內文
- **THEN** 它們的 payload 沒有 `template`

#### Scenario: 內容不同的不合併
- **WHEN** 三頁的頁碼版位分別是 1、2、5
- **THEN** 產出三筆 `template` 為 `placeholder` 的文字 node，各指向自己的頁

