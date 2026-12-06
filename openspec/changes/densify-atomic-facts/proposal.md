## Why

Extract 現在讀得正確，但驗收測試 1 的命中率停在 17–18／20。沒中的題目卡在 Densify：一頁合成一個單元，單位太大，agent 讀到正確的頁卻引用別頁，或同一個答案出現在兩頁時引用了另一頁。另外，20 題、一份文件分辨不出 17 和 18 的差別，之後的改動沒有辦法量出效果。

## What Changes

- 新增 Densify plugin `core.densify.facts`：由 model 把每一頁拆成原子事實（`core/unit.fact@0`），每筆是一句可以單獨閱讀的陳述，support 指向它依據的 Extract node，位置因此精確到圖形或儲存格。
- 程式檢查每筆事實：引用的 node 存在、事實裡的數字與代號出自引用的 node、每個輸入 node 都有交代（被引用或註明略過的原因）。不通過的事實不提交。
- 表格由程式逐列拆成事實（不經 model），位置指到該列，空白格標明為空白。
- 既有的一頁一單元（`core/unit.page@0`）保留，作為事實的上下文；檢索以事實為主。
- 驗收測試 1 輸出逐題結果：檢索有沒有取回正確的頁、agent 有沒有引用正確的頁，分開記錄。
- 評測題組擴大：加入以 `sample-03` 出題的題目（表格儲存格、散佈圖數值、備忘稿、隱藏的投影片），並提供重複執行 N 次、彙整每題命中次數的指令。
- 測試 1 的門檻（0.8）與計分的 20 題不變。新增的題目與指標只記錄，不影響通過與否。

## Capabilities

### New Capabilities
- `densify-facts`: 原子事實的產出、事實的程式檢查、與頁單元的關係。

### Modified Capabilities
- `acceptance-harness`: 新增逐題結果紀錄、陷阱樣本題組、重複執行的彙整。

## Impact

- 新增 `plugins/densify_facts/`；`plugins/densify_basic` 不變。
- Compose 與檢索要能處理兩種單元（事實、頁），`plugins/compose_*` 與 access layer 的查詢可能要調整。
- `spec/A1-contract-and-interfaces.md`：`core/unit.fact@0` 的 payload 定義；版本升為 0.8-draft。
- `tests/acceptance/`：題目檔格式加欄位、測試 1 的輸出、新的彙整指令。
- 每份文件多出每頁一次的 model 呼叫（`sample-02` 約 10 次），pipeline 時間與 gateway 用量增加。
- 不在範圍內：Cluster、Synthesize、其他格式的解析 plugin、pptx 尚未擷取的內容（SmartArt 等）。
