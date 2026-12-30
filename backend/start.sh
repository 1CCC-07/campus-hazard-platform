#!/usr/bin/env bash
# 启动后端：./start.sh [port] [--reseed]
set -euo pipefail
cd "$(dirname "$0")"
PORT="${1:-8000}"
if [[ "${2:-}" == "--reseed" ]]; then python3 -m app.seed; fi
if [[ -f .server.pid ]] && kill -0 "$(cat .server.pid)" 2>/dev/null; then
  kill "$(cat .server.pid)" 2>/dev/null || true; sleep 1
fi
# 演示账号仅供本机体验，使用服务器的默认回环监听。
unset UVICORN_HOST
nohup python3 -m uvicorn app.main:app --port "$PORT" > .server.log 2>&1 &
echo $! > .server.pid
sleep 2
if ! kill -0 "$(cat .server.pid)" 2>/dev/null; then
  echo "启动失败，请检查 .server.log 及首次初始化所需的 CAMPUS_DEMO_PASSWORD。" >&2
  exit 1
fi
echo "backend started: pid=$(cat .server.pid) port=${PORT}"
