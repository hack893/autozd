#!/bin/bash
# ============================================================
# 自动账单系统 — LXC 容器内部署脚本
# ============================================================
# 由 deploy-pve.sh 调用，或手动在 LXC 容器内执行：
#   bash /opt/autozd/scripts/deploy-inside.sh
# ============================================================
set -euo pipefail

PROJECT_DIR="${1:-/opt/autozd}"

echo "[deploy-inside] 项目目录: $PROJECT_DIR"
cd "$PROJECT_DIR"

# 创建必要目录
mkdir -p data output logs

# 创建 .env（如果不存在）
if [ ! -f .env ] && [ -f .env.example ]; then
    cp .env.example .env
    echo "[deploy-inside] 已从 .env.example 创建 .env"
    echo "[deploy-inside] ⚠️  请编辑 .env 填入真实的 API Key 和飞书密钥"
fi

# 构建并启动
echo "[deploy-inside] 构建 Docker 镜像..."
docker compose build

echo "[deploy-inside] 启动容器..."
docker compose up -d

# 验证
echo "[deploy-inside] 检查运行状态..."
sleep 3
if docker ps --filter name=autozd --format '{{.Status}}' | grep -q "Up"; then
    echo "[deploy-inside] ✅ 部署成功！"
    echo ""
    echo "  Web UI: http://$(hostname -I | awk '{print $1}'):8080"
else
    echo "[deploy-inside] ❌ 容器启动失败，查看日志："
    docker compose logs --tail=20
    exit 1
fi
