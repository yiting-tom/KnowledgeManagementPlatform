#!/bin/bash
# fetch.sh URL REMOTE_PATH [HOST]：由跳板主機直接下載（不經筆電）並串流到內部主機，可續傳。
# 需要的環境變數（實際值見團隊內部文件，不寫進 repo）：
#   KMP_JUMP_HOST    跳板主機的 ssh 別名
#   KMP_REMOTE_USER  內部主機的帳號
#   KMP_OCR_HOST     內部主機（沒給 HOST 參數時用它）
# The jump host's LAN DNS blocks huggingface.co, so hosts are resolved via 1.1.1.1 and pinned with --resolve,
# trying every IP from several public resolvers until one accepts a TLS connection: answers rotate between
# CloudFront edge sets and some (3.169.x) time out from this LAN.
: "${KMP_JUMP_HOST:?請設定 KMP_JUMP_HOST（跳板主機的 ssh 別名）}"
: "${KMP_REMOTE_USER:?請設定 KMP_REMOTE_USER（內部主機的帳號）}"
host=${3:-${KMP_OCR_HOST:?請設定 KMP_OCR_HOST（內部主機），或給第三個參數 HOST}}
ssh "$KMP_JUMP_HOST" bash -s -- "$1" "$2" "$host" "$KMP_REMOTE_USER" <<'REMOTE'
url=$1; dst=$2; host=$3; user=$4
R() { ssh "$user@$host" "$1"; }  # only ever fed by a pipe or </dev/null below
pin() {  # host -> "--resolve host:443:ip" for a reachable ip; last good ip cached in /tmp/pin.<host>
  c=/tmp/pin.$1
  for round in 1 2 3 4 5 6; do
    for ip in $(cat $c 2>/dev/null; for d in 1.1.1.1 1.0.0.1 8.8.8.8 9.9.9.9; do dig +short +time=3 +tries=1 @$d "$1"; done | grep -E '^[0-9.]+$' | awk '!s[$0]++'); do
      curl -s -m 6 -o /dev/null --resolve "$1:443:$ip" "https://$1/" && { echo $ip > $c; echo "--resolve $1:443:$ip"; return; }
    done; sleep 10
  done; echo "no reachable ip for $1" >&2; return 1; }
h=$(echo "$url" | cut -d/ -f3); P=$(pin "$h") || exit 1
loc=$(curl -sI -m 20 $P "$url" | awk 'tolower($1)=="location:"{print $2}' | tr -d '\r' | tail -1)
[ -n "$loc" ] || loc=$url
[[ $loc == /* ]] && loc=https://$h$loc  # small (non-LFS) files redirect to a relative path
ch=$(echo "$loc" | cut -d/ -f3); [ "$ch" = "$h" ] && CP=$P || CP=$(pin "$ch") || exit 1
total=$(curl -sI -m 20 $CP "$loc" | awk 'tolower($1)=="content-length:"{v=$2} END{print v+0}' | tr -d '\r')
[ "$total" -gt 0 ] || { echo "FAIL no size $dst"; exit 1; }
[ "$(R "stat -c %s $dst 2>/dev/null || echo 0" </dev/null)" = "$total" ] && { echo "have $dst"; exit 0; }
for try in 1 2 3 4 5 6; do
  have=$(R "mkdir -p \$(dirname $dst); stat -c %s $dst.part 2>/dev/null || echo 0" </dev/null)
  [ "$have" -lt "$total" ] && curl -sf --retry 3 $CP -r "$have-" "$loc" | R "cat >> $dst.part"
  have=$(R "stat -c %s $dst.part 2>/dev/null || echo 0" </dev/null)
  [ "$have" -eq "$total" ] && R "mv $dst.part $dst" </dev/null && { echo "ok $dst ($total)"; exit 0; }
  [ "$have" -gt "$total" ] && { echo "FAIL oversize $dst $have/$total"; exit 1; }
  echo "retry $try $dst $have/$total"; sleep 10
done
echo "FAIL $dst"; exit 1
REMOTE
