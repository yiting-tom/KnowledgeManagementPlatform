## ADDED Requirements

### Requirement: 產出原子事實
Densify SHALL 提供一個 plugin，把每一頁的 Extract node 拆成 `core/unit.fact@0`。每筆事實 SHALL 是一句可以單獨閱讀的陳述，並以 support 指向它依據的 Extract node。

#### Scenario: 表格的一格成為一筆事實
- **WHEN** 一頁有一張帶表頭的表格
- **THEN** 由儲存格產生的事實包含該列與該欄的表頭文字，support 指向該表格的 node

#### Scenario: 位置精確到元素
- **WHEN** 一筆事實只依據一個文字方塊
- **THEN** 它的 `lineage.locators` 指向該文字方塊，而不是整頁

#### Scenario: 作者保留的內容
- **WHEN** 事實依據的 node 來自備忘稿或隱藏的投影片
- **THEN** 該事實標為 `visibility: retained`

### Requirement: 表格逐列成為事實
表格 SHALL 由程式逐列拆成事實，不呼叫 model。每個資料列 SHALL 產生一筆事實，內容為各欄表頭與該列的值，位置指到該列。空白的儲存格 SHALL 在事實中寫為「無」，不得省略。合併儲存格的值 SHALL 出現在它涵蓋的每一列的事實中，並註明同上或同左。多層表頭 SHALL 以路徑表示。程式判斷不出表頭的表格 SHALL 保留為一筆並留下 warning。

#### Scenario: 大表格中的一列
- **WHEN** 一張 30 列、10 欄的表格
- **THEN** 產生 30 筆事實，每筆的 `lineage.locators` 指到該列，而不是整張表

#### Scenario: 空白的儲存格
- **WHEN** 某一列有儲存格是空白
- **THEN** 該列的事實列出該欄的表頭，值為「無」

#### Scenario: 合併儲存格
- **WHEN** 一個儲存格往下合併三列
- **THEN** 三列的事實都帶有它的值，後兩列註明同上

#### Scenario: 兩層表頭
- **WHEN** 表頭有兩列，上層的一格橫跨下層的兩格
- **THEN** 事實中這兩欄的表頭寫成「上層 / 下層」

### Requirement: 事實由程式核對
Plugin SHALL 在產出前核對每筆事實：引用的 node 存在，且事實中的數字與英數代號出現在引用的 node 的文字中。不通過的事實 SHALL NOT 產出，並留下 warning。

#### Scenario: 數字不在引用的 node 裡
- **WHEN** model 回覆的事實含有引用的 node 裡沒有的數字
- **THEN** 該事實不產出，檢查結果有一筆 warning 指出該頁

#### Scenario: 一頁沒有事實通過
- **WHEN** 一頁有內容但沒有任何事實通過核對
- **THEN** 檢查結果有一筆 error

### Requirement: 每個輸入都有交代
每個輸入 node SHALL 不是被至少一筆事實引用，就是列在略過清單並附原因。兩者皆非的 node SHALL 留下 warning。

#### Scenario: model 漏掉一段文字
- **WHEN** 一個有文字的 node 沒有被任何事實引用，也沒有被標為略過
- **THEN** 檢查結果有一筆 warning 指向該 node

### Requirement: 頁單元保留
既有的 `core/unit.page@0` SHALL 繼續產出。關閉原子事實的 plugin 時，pipeline SHALL 仍可走完並發佈。

#### Scenario: 關閉原子事實
- **WHEN** project 的設定關閉原子事實的 plugin
- **THEN** pipeline 走完，artifact 的內容來自頁單元
