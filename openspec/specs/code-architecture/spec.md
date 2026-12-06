# code-architecture Specification

## Purpose
TBD - created by archiving change acceptance-test-harness. Update Purpose after archive.
## Requirements
### Requirement: 目錄結構
Repo SHALL 採用 `design.md` 第 1 點的目錄結構：`packages/kmp-sdk`、`packages/kmp-platform`、`plugins/<name>`、`agents/<name>`、`tests/acceptance`、`tests/conformance`、`deploy`。根目錄的 `pyproject.toml` SHALL 是 uv workspace，納入 `packages/*`、`plugins/*`、`agents/*`。

#### Scenario: 全新環境可安裝並執行測試
- **WHEN** 在全新的 checkout 執行 `uv sync` 後執行 `uv run pytest`
- **THEN** 相依套件安裝成功，pytest 能收集到測試而沒有 import 錯誤

#### Scenario: 新增一個 plugin
- **WHEN** 開發者在 `plugins/<name>/` 建立含 `pyproject.toml` 的套件
- **THEN** 該套件不需修改根目錄的設定即被納入 workspace

### Requirement: SDK 不依賴平台
`kmp-sdk` MUST NOT import `kmp_platform`，且除 Python 標準函式庫外 MUST NOT 有執行期相依。

#### Scenario: SDK 內出現對平台的 import
- **WHEN** `packages/kmp-sdk` 中任何檔案 import `kmp_platform`
- **THEN** 依賴規則的檢查測試失敗，並指出檔案與行號

### Requirement: Plugin 與 agent 只依賴 SDK
`plugins/` 與 `agents/` 之下的程式碼，以及 `tests/acceptance/agents`、`tests/acceptance/plugins` 之下的程式碼，MUST NOT import `kmp_platform`。

#### Scenario: Plugin import 平台內部模組
- **WHEN** `plugins/` 下任何檔案 import `kmp_platform`
- **THEN** 依賴規則的檢查測試失敗，並指出檔案與行號

#### Scenario: 目錄尚未建立
- **WHEN** `plugins/` 或 `agents/` 目錄尚不存在
- **THEN** 檢查測試通過，並在目錄出現後自動涵蓋它

### Requirement: 驗收測試不依賴平台實作
`tests/acceptance` 下的測試、fake 與測試框架自有的程式碼 MUST NOT import `kmp_platform`。真實系統的 driver SHALL 放在 `kmp_platform` 內，經 `KMP_DRIVER` 指定。

#### Scenario: 測試直接 import 平台模組
- **WHEN** `tests/acceptance` 下任何檔案 import `kmp_platform`
- **THEN** 依賴規則的檢查測試失敗

