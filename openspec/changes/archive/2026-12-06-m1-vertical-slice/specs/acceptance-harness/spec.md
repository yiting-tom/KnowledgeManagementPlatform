## ADDED Requirements

### Requirement: 題目須為改寫
計分的題目 SHALL 以不同於原文的用字表達，使只做字面比對的系統無法全數命中。

#### Scenario: Fake 的命中率
- **WHEN** 以 fake 執行測試 1
- **THEN** fake 的命中率低於 1.0，自我檢驗以較低的門檻執行，結構條件仍須全數成立

#### Scenario: 題目與標準答案一致
- **WHEN** 執行自我檢驗
- **THEN** 每題的 `slide` 與 `fact` 仍可在 `sample-02.expected.json` 中找到
