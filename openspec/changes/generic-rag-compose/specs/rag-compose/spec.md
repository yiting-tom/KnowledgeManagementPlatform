## ADDED Requirements

### Requirement: 任何成品的部件切成檢索段落
Compose SHALL 提供 `core.compose.rag_any`：設定 `conversions` 的每一筆 SHALL 把 `sources` 列出的部件紀錄切成 `core/chunk@0` 段落，`payload.part` 是該筆的 `label`。`sources` 的寫法 SHALL 與 `core.compose.okf_any` 相同。轉換 SHALL 只看部件型別，不看內容。

#### Scenario: 同一份來源清單用於兩個 Compose
- **WHEN** 同一份 `sources` 同時設定給 `core.compose.okf_any` 與 `core.compose.rag_any`
- **THEN** 兩者都通過設定檢查，`core.compose.rag_any` 輸出一批段落，`core.compose.okf_any` 的輸出不變

#### Scenario: 不認得的型別
- **WHEN** 輸入有不認得的紀錄型別，或 `sources` 有不認得的部件型別
- **THEN** 那些紀錄列在 `dropped`，並回報 `rag_unknown_type` 或 `rag_skipped` 警告

### Requirement: 段落回指原紀錄
每段的 payload SHALL 有 `text`、`key`、`part`、`src`。`src` SHALL 寫明來源部件、型別、鍵或表或路徑、紀錄 id，檔案段 SHALL 另帶字元位置 `span`。段落 SHALL NOT 帶 `refs`。`support` SHALL 指向來源紀錄。

#### Scenario: 命中後回到原紀錄
- **WHEN** 取用方以 MCP `search` 命中一段，且發佈清單附上了來源部件
- **THEN** 取用方以 `src` 經 `follow`、`traverse`、`select` 或 `read` 取得原紀錄

### Requirement: 四個保證
對合法的輸入，轉換 SHALL 一定完成。每筆選到的紀錄 SHALL 在至少一段的 `support` 裡，否則 SHALL 列為略過並寫明原因。每個有文字的檔，各段 `span` 的聯集 SHALL 等於全文。每段 SHALL 通過平台 retrieval 部件寫入時的全部上限。輸入順序打亂後輸出 SHALL 逐位元組相同。資料增加時，原有段落的鍵 SHALL 不變，已知例外除外。

#### Scenario: 一段的 meta 會超過上限
- **WHEN** 一段的來源位置太多，發佈後 `meta` 會超過 65,536 位元組
- **THEN** 那一段不輸出，回報 `rag_too_big` 警告，只在那一段的紀錄列在 `dropped`，其他段照常輸出

#### Scenario: 提示 skip
- **WHEN** 一筆 `conversions` 的 `skip` 列出一個部件
- **THEN** 那個部件不切段，它的每筆紀錄列在 `dropped`，原因寫明「設定 skip 列出這個部件」
