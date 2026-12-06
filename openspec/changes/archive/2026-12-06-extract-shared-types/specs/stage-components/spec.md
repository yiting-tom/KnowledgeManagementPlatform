## MODIFIED Requirements

### Requirement: 同階段 plugin 以 type 串接
同一階段可安裝多個 plugin。Plugin 的輸入 SHALL 為上游階段的現行輸出，加上同階段其他 plugin 的現行輸出中符合其 `input_types` 的 record；plugin MUST NOT 讀到自己的輸出。框架 SHALL 依 type 的相符關係決定同階段內的執行順序，不需另外的流程定義。不同 plugin 之間的相符關係 MUST NOT 形成循環。Plugin 的 `input_types` 與它自己的 `output_types` 相符不算循環。

#### Scenario: 下游部件讀到上游部件的產出
- **WHEN** 同一階段中甲的 `output_types` 含 `core/node.picture@0`，乙的 `input_types` 含 `core/node.picture@0`
- **THEN** 乙在甲之後執行，且乙的 `inputs` 含甲對該處理單位產出的 picture record

#### Scenario: 循環被拒絕
- **WHEN** 安裝的 plugin 使同一階段內不同 plugin 之間的 type 相符關係形成循環
- **THEN** 安裝失敗，訊息指出形成循環的 plugin 名稱

#### Scenario: 讀寫同一個 type
- **WHEN** 甲輸出 `core/node.structure@0`，乙的 `input_types` 與 `output_types` 都含 `core/node.structure@0`
- **THEN** 安裝成功，乙在甲之後執行，乙的輸入含甲的 structure record 而不含乙自己的
