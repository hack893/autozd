#!/bin/bash
set -e

# ========================================
# 自动账单系统 - Docker 入口脚本
# ========================================
#
# 敏感信息通过环境变量传入（settings.yml 无需修改）：
#   DEEPSEEK_API_KEY     → llm.api_key
#   BILLS_DIR            → paths.bills_dir（默认 /bills）
#   FEISHU_APP_ID        → feishu.app.app_id
#   FEISHU_APP_SECRET    → feishu.app.app_secret
#   FEISHU_WEBHOOK_URL   → feishu.webhook_url
#
# 全部由 Python 层 (src/config/loader.py) 读取，无需 sed 改 YAML
# ========================================

# --- 确保 bills_dir 默认指向容器内的 NAS 挂载点 ---
# LXC 层已通过 bind mount 把 NAS 映射到 /bills
# 如果没有显式设置 BILLS_DIR，默认 /bills
if [ -z "$BILLS_DIR" ] && [ -z "$AUTOZD_BILLS_DIR" ]; then
    export BILLS_DIR=/bills
    echo "[entrypoint] BILLS_DIR 默认 = /bills"
fi

# --- 初始化数据库 ---
# init-db 是幂等的（CREATE IF NOT EXISTS），重复执行安全
echo "[entrypoint] 初始化数据库..."
python main.py init-db

# --- 根据命令启动 ---
case "${1:-ui}" in
    ui)
        echo "[entrypoint] 启动 Web UI（gunicorn 生产模式）..."
        exec gunicorn -b 0.0.0.0:8080 \
            -w 1 \
            --threads 4 \
            --access-logfile - \
            --error-logfile - \
            --log-level info \
            --timeout 120 \
            "src.web:app"
        ;;
    daily|confirm|monthly|quote|payment|agent|feishu-quote|check-source|status|list-drafts|init-db)
        echo "[entrypoint] 执行: python main.py $*"
        exec python main.py "$@"
        ;;
    bash|sh)
        exec "$@"
        ;;
    *)
        echo "[entrypoint] 未知命令: $1"
        echo "可用命令: ui（默认）, daily, confirm, monthly, quote, agent, bash"
        exit 1
        ;;
esac
