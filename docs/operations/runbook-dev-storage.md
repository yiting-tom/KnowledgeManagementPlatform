# 開發環境的儲存問題

| | |
|---|---|
| 狀態 | 兩個問題都已找到原因（2026-12-23）。Milvus 的問題已修正並驗證 |
| 範圍 | 開發機上 `deploy/compose.yaml` 的三個儲存：PostgreSQL、MinIO、Milvus（`milvusdb/milvus:v2.6.27`，內嵌 etcd）。容器由 OrbStack 執行 |
| 設定檔 | `deploy/milvus/embedEtcd.yaml`、`deploy/milvus/user.yaml`，由 `deploy/compose.yaml` 掛載 |

這一頁記兩個問題：

- 第 1–8 節：Milvus 重啟時 panic（`leader changed`）。
- 第 9 節：開發機闔蓋後，容器的時鐘落後，MinIO 拒絕請求。

## 0. 名詞

- etcd：Milvus 存中繼資料用的鍵值資料庫。standalone 版把 etcd 內嵌在 Milvus 的行程裡。
- entry：etcd 記錄的一筆寫入動作。
- snapshot：etcd 在某個時間點存下的完整狀態。重啟時，etcd 從最近的 snapshot 開始，再重放之後的 entry。
- `snapshot-count`：etcd 每累積多少筆 entry 做一次 snapshot。
- session：Milvus 各元件啟動時在 etcd 登記的資料。
- 選主：etcd 啟動後選出 leader 的過程。選主完成前，etcd 不處理讀寫。

## 1. Milvus 重啟時 panic：症狀

- Milvus 容器啟動幾秒後結束，結束代碼是 134。
- 容器的紀錄裡有 `panic: etcdserver: leader changed`。
- 每次重啟都一樣，不會自己好。

## 2. 根本原因

1. 內嵌 etcd 的 `snapshot-count` 預設是 100000。etcd 每 100000 筆 entry 才做一次 snapshot。
2. 重啟時，etcd 要重放上次 snapshot 之後的全部 entry。
3. 待重放的 entry 超過 5000 筆時，etcd 拒絕寫入（`ErrTooManyRequests`）。
4. Milvus v2.6.27 啟動時，session 初始化不檢查這個錯誤。
5. Milvus 接著在選主完成前讀取 etcd，收到 `leader changed`，然後 panic。

所以距離上次 snapshot 超過約 5000 筆 entry 時，每次重啟都失敗。開發機上反覆建立與刪除 collection 時，entry 可能很快超過這個數字。

## 3. 修法

把內嵌 etcd 的 `snapshot-count` 設成 4000。這樣待重放的 entry 不會超過 5000 筆。

兩個設定檔：

- `deploy/milvus/embedEtcd.yaml`：內嵌 etcd 的設定，內容是 `snapshot-count: 4000`。
- `deploy/milvus/user.yaml`：Milvus 會讀 `/milvus/configs/user.yaml` 覆蓋預設設定。這個檔用 `etcd.config.path` 指到 `/milvus/configs/embedEtcd.yaml`。

`deploy/compose.yaml` 把兩個檔以唯讀方式掛到容器的 `/milvus/configs/`。新建的環境啟動時直接用到這兩個檔。

## 4. 已經壞掉的環境怎麼救

1. 先備份 volume（第 6 節）。
2. 把兩個設定檔放進容器的 `/milvus/configs/`。用 compose 重建容器時，掛載會放進去。不重建時，用 `docker cp` 放進去。
3. 啟動容器一次。這一次仍會 panic。但是 etcd 會用新的設定寫出新的 snapshot。
4. 再啟動一次。這一次會成功。
5. 依第 7 節確認健康狀態。

## 5. 驗證結果（2026-12-23）

- 修正後，停止再啟動 Milvus 3 次。
- 每次啟動後約 15 秒，客戶端可以連線。
- 205 個 collection 都在。

## 6. 動資料目錄之前先備份 volume

compose 的專案名稱是 `kmp`（`deploy/compose.yaml` 的 `name`）。依 compose 的預設命名，Milvus 的容器是 `kmp-milvus-1`，volume 是 `kmp_milvus`。執行前用 `docker ps -a` 與 `docker volume ls` 確認實際的名稱。

```bash
docker stop kmp-milvus-1
docker run --rm -v kmp_milvus:/data:ro -v "$PWD":/backup alpine \
  tar czf /backup/milvus-volume-$(date +%Y%m%d-%H%M).tgz -C /data .
docker start kmp-milvus-1
```

還原時，先停止容器，清空 volume，再把備份解開：

```bash
docker stop kmp-milvus-1
docker run --rm -v kmp_milvus:/data -v "$PWD":/backup alpine \
  sh -c 'rm -rf /data/* && tar xzf /backup/<備份檔> -C /data'
docker start kmp-milvus-1
```

備份檔可能很大。不要把備份檔放進 repo。

## 7. 注意事項

### 7.1 健康檢查要在容器裡做

compose 只把 19530 開到主機。9091（Milvus 的健康檢查埠）沒有開到主機。所以要在容器裡查：

```bash
docker exec kmp-milvus-1 curl -s localhost:9091/healthz
```

### 7.2 開發機睡眠後的處理

開發機進入睡眠後，OrbStack 可能沒有回應。重啟 OrbStack 之後，三個容器（PostgreSQL、MinIO、Milvus）不會自己啟動，因為 `deploy/compose.yaml` 沒有設定重啟策略。要手動啟動：

```bash
docker compose -f deploy/compose.yaml start
```

## 8. 現有容器的狀態

- 開發機上現有的 Milvus 容器，設定檔是用 `docker cp` 放進去的。
- `deploy/compose.yaml` 的掛載還沒有套用到這個容器。套用掛載會重建容器，所以這一輪沒有做。
- 新建的環境會直接用到掛載。
- 現有的容器被重建時，`docker cp` 放進去的檔會消失，改由掛載提供。兩者的內容相同。

## 9. 開發機闔蓋時的時鐘落後

### 9.1 症狀

- 測試大量失敗。錯誤是 MinIO 的 `RequestTimeTooSkewed`。
- 實測一次是 32 個失敗加 14 個錯誤。

### 9.2 原因

1. 開發機闔蓋後，反覆進入睡眠。
2. OrbStack 的 VM 在睡眠期間暫停，所以容器的時鐘落後主機。實測一次落後 32 分鐘。
3. MinIO 拒絕時間差太大的請求。

### 9.3 檢查方法

比較主機與容器的時間：

```bash
date -u
docker exec kmp-minio-1 date -u
```

容器名稱依 compose 的預設命名（第 6 節）。兩個時間差很多時，就是這個問題。

### 9.4 處理

1. 重啟 OrbStack。
2. 啟動三個容器（第 7.2 節）。時鐘會對齊。
3. 跑測試時，讓開發機保持喚醒。
