#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x ./backend/.venv/bin/python ]; then
    echo "找不到 backend/.venv/bin/python，请确认本项目预装环境完整。" >&2
    exit 1
fi
if [ -L data ] || [ -L data/snapshots ] || [ -L data/erp_sandbox.db ]; then
    echo "拒绝使用符号链接作为账套目录或数据库。" >&2
    exit 1
fi
umask 077
mkdir -p data/snapshots
export TMPDIR="$PWD/data" PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1

if [ "${1:-}" = "--dev" ]; then
    echo "启动双端口联调模式：后端 API http://127.0.0.1:8890  |  前端 Vite http://127.0.0.1:5188"
    ./backend/.venv/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8890 --workers 1 &
    BACK_PID=$!
    trap 'kill "$BACK_PID" 2>/dev/null || true' EXIT INT TERM
    cd frontend && exec npm run dev
fi

if [ ! -f frontend/dist/index.html ] && command -v npm >/dev/null 2>&1; then
    echo "首次构建前端离线产物..."
    (cd frontend && npm run build)
fi

HOST="${SANDBOX_HOST:-127.0.0.1}"
PORT="${SANDBOX_PORT:-8890}"

if [ -f frontend/dist/index.html ]; then
    echo "================================================================"
    echo " 云枢 ERP · 双模业财离线实操沙箱已就绪"
    echo " 浏览器访问地址: http://${HOST}:${PORT}/"
    echo " (如需前端热更新端口 5188，请运行: ./run_sandbox.sh --dev)"
    echo "================================================================"
else
    echo "前端构建尚未就绪，仅启动后端 API: http://${HOST}:${PORT}/api/system/state"
fi
exec ./backend/.venv/bin/python -m uvicorn backend.app.main:app --host "$HOST" --port "$PORT" --workers 1
