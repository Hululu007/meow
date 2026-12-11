#!/bin/sh
# 定时把部署用 git 克隆更新到最新 main，并让运行中的 MeowBot 重建索引。
# 用法：MEOW_REPO=/srv/meow-repo MEOW_COMPOSE_DIR=/srv/meowbot ./update-docs.sh
# cron：*/10 * * * * MEOW_REPO=... MEOW_COMPOSE_DIR=... /path/update-docs.sh
set -eu

REPO=${MEOW_REPO:-/srv/meow-repo}
COMPOSE_DIR=${MEOW_COMPOSE_DIR:-/srv/meowbot}
BRANCH=${MEOW_BRANCH:-main}
VIEW_URL=${MEOW_VIEW_URL:-http://127.0.0.1:18088}
LOG=${MEOW_UPDATE_LOG:-$COMPOSE_DIR/update-docs.log}
LOCK=${MEOW_UPDATE_LOCK:-/tmp/meow-update-docs.lock}

exec 9>"$LOCK"
flock -n 9 || exit 0
exec >>"$LOG" 2>&1
echo "[$(date '+%F %T')] start"

TOKEN=$(sed -n 's/^QQBOT_VIEW_TOKEN=//p' "$COMPOSE_DIR/.env" | head -1)
cd "$REPO"
OLD=$(git rev-parse HEAD)
if ! git fetch --depth=1 origin "$BRANCH"; then
  echo "fetch failed; keep $OLD"
  exit 0
fi
NEW=$(git rev-parse "origin/$BRANCH")
if [ "$OLD" = "$NEW" ]; then
  echo "no change ($OLD)"
  exit 0
fi
git reset --hard "$NEW"
echo "updated $OLD -> $NEW"

# 文档/代码内容变了，通知 bot 重建检索索引；失败不阻塞下次定时任务。
if [ -n "$TOKEN" ]; then
  for _ in 1 2 3 4 5; do
    if curl -fsS --max-time 10 -X POST "$VIEW_URL/api/action" \
      -H 'Content-Type: application/json' \
      -H 'X-Requested-With: meow' \
      -H "X-Meow-Token: $TOKEN" \
      -d '{"action":"index.rebuild"}' >/tmp/meow-reindex.json 2>/dev/null; then
      echo "reindex ok: $(cat /tmp/meow-reindex.json)"
      exit 0
    fi
    sleep 3
  done
  echo "reindex failed; will rebuild on next restart"
fi
