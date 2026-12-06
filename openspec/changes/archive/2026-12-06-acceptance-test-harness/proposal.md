## Why

Skeleton 的完成條件是九個端到端驗收測試全數通過（`design-notes.html` 10.2，D91），但這九個測試目前只是文字描述，五個組從第 2 週起同時開工時沒有共同、可執行的「完成」定義。同時專案還沒有任何程式碼，各組的程式碼要放在哪裡、誰可以依賴誰，也沒有定。這兩件事必須在第 1 週（M0）定下來：目錄與依賴方向一旦各組各自長出來就很難收回，而測試越早寫成程式，越早發現 A1 規格不夠用的地方。

## What Changes

- 定下 Python monorepo 的目錄結構與依賴規則：第三方（plugin、agent 開發者）只能依賴 SDK；平台各模組對應工作項目 A2–E3；行程的切分依「誰持有哪一組憑證」決定。本次只建立會用到的部分，其餘目錄由各組開工時建立。
- 建立 `kmp-sdk` 套件的**介面宣告**：把 A1 第 1、4、5、7、8 節的資料形狀與函式簽名寫成 Python 型別（dataclass、Protocol）。只有宣告，沒有行為。
- 建立驗收測試框架 `tests/acceptance`：
  - 一個 `Driver` 介面，測試只經由它操作受測系統；
  - 九個 pytest 測試，依里程碑 M1、M2、M3 標記；
  - 由測試框架自己擁有的探測用 agent 與替換用 Extract plugin，只依賴 SDK；
  - 一個記憶體內的假系統（fake driver），以及「植入缺陷後對應的測試必須失敗」的自我檢驗。
- 以 `samples/` 的檔案與標準答案作為判定依據；新增一份題目檔，把標準答案中的事實對應到問題。
- 測試 9 改用測試框架自帶的替換用 pptx Extract plugin，不再需要另外產生 pdf 測試資料。

受測系統尚未實作，九個測試對真實系統目前全部失敗，這是預期狀態。

## Capabilities

### New Capabilities

- `code-architecture`：monorepo 的目錄結構、套件邊界、依賴方向，以及可自動檢查的依賴規則。
- `sdk-interfaces`：`kmp-sdk` 提供的介面宣告，內容與 `spec/A1-contract-and-interfaces.md` 一一對應。
- `acceptance-harness`：Driver 介面、九個驗收測試的判定條件、里程碑標記、測試框架自有的 agent 與 plugin、fake driver 與缺陷自我檢驗。

### Modified Capabilities

無。`openspec/specs/` 目前沒有既有規格。

## Impact

- **新增程式碼**：根目錄 `pyproject.toml`（uv workspace）、`packages/kmp-sdk/`、`tests/acceptance/`。
- **新增相依**：`pytest`、`python-pptx`（測試時產生帶識別字串的文件副本，以及替換用 plugin 讀取 pptx）。Python 3.11 以上。
- **對各組的影響**：各組的程式碼位置與可依賴的對象由本次定下；各組的「完成」以對應的驗收測試通過為準。平台的整合負責人須隨里程碑實作真實系統的 driver。
- **對 A1 的影響**：撰寫過程中發現的規格缺口記在 `design.md` 的 Open Questions，須在 M0 審閱時一併處理。
- **文件**：`samples/README.md` 中測試 9 的說明須更新。
