"""平台本體。M1：單一行程的最小切片，目標是驗收測試 1。

M1 不提供的保證（屬於 M2、M3）：plugin 與 agent 的行程隔離、Keycloak、審核、撤回、版本鎖定、
agent memory、依 project 分開的 gateway key。模組之間只經各模組的公開函式互相呼叫。
"""
