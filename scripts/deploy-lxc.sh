#!/bin/bash
# ============================================================
# 自动账单系统 — LXC 容器内部署脚本（纯 LXC，无 Docker）
# ============================================================
# 由 deploy-pve.sh 自动调用，或手动在 LXC 容器内执行：
#   bash /opt/autozd/scripts/deploy-lxc.sh
# ============================================================
set -euo pipefail

PROJECT_DIR="${1:-$(cd "$(dirname "$0")/.." && pwd)}"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BOLD='\033[1m'; NC='\033[0m'
info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
err()   { echo -e "${RED}[ERR]${NC} $*" >&2; }

cd "$PROJECT_DIR"
info "项目目录: $PROJECT_DIR"

# ============================================================
echo -e "\n${BOLD}[1/6] 安装系统依赖${NC}"
apt-get update -qq
apt-get install -y -qq \
    python3 \
    python3-pip \
    python3-venv \
    curl \
    cifs-utils \
    inotify-tools \
    sqlite3
info "系统依赖安装完成"

# ============================================================
echo -e "\n${BOLD}[2/6] 创建 Python 虚拟环境${NC}"

if [ ! -d venv ]; then
    python3 -m venv venv
    info "虚拟环境已创建"
else
    info "虚拟环境已存在"
fi

source venv/bin/activate
info "安装 Python 依赖..."
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt
info "Python 依赖安装完成"

# ============================================================
echo -e "\n${BOLD}[3/6] 创建运行时目录${NC}"

mkdir -p data output logs tmp
mkdir -p /opt/autozd/data
chmod 755 data output logs /opt/autozd/data

# .env 文件（从 .env.example 生成，如不存在）
if [ ! -f .env ] && [ -f .env.example ]; then
    cp .env.example .env
    warn "已从 .env.example 创建 .env"
    warn "⚠️  请编辑 .env 填入真实的 API Key 和飞书密钥"
fi

info "运行时目录已创建"

# ============================================================
echo -e "\n${BOLD}[4/6] 配置 systemd 服务${NC}"

SERVICE_FILE="/etc/systemd/system/autozd.service"

if [ ! -f "$SERVICE_FILE" ]; then
    cp scripts/autozd.service "$SERVICE_FILE"
    info "autozd.service 已安装"
else
    info "autozd.service 已存在"
fi

# 替换工作路径为实际路径
sed -i "s|/opt/autozd|$PROJECT_DIR|g" "$SERVICE_FILE"

systemctl daemon-reload
info "systemd 已重载"

# ============================================================
echo -e "\n${BOLD}[5/6] 启动应用${NC}"

systemctl enable autozd
systemctl restart autozd
info "autozd 服务已启用并启动"

# 等待启动
sleep 3
if systemctl is-active autozd &>/dev/null; then
    info "✅ autozd 服务运行中"
else
    warn "⚠️  autozd 服务未正常运行，查看日志："
    systemctl status autozd --no-pager 2>&1 | head -20
    journalctl -u autozd -n 20 --no-pager 2>/dev/null || true
fi

# ============================================================
echo -e "\n${BOLD}[6/6] 配置定时任务（systemd timer）${NC}"

# 安装每日扫描 timer（替代 cron，无需安装 cron 包）
for unit in autozd-daily.service autozd-daily.timer; do
    cp "scripts/$unit" "/etc/systemd/system/$unit"
    sed -i "s|/opt/autozd|$PROJECT_DIR|g" "/etc/systemd/system/$unit"
done

systemctl daemon-reload
systemctl enable autozd-daily.timer
systemctl start autozd-daily.timer

info "✅ 定时扫描 timer 已启用（每天 20:05，容器关机后自动补跑）"
info "   查看: systemctl status autozd-daily.timer"
info "   日志: journalctl -u autozd-daily.service"

# 清理旧的 cron 文件（如有）
if [ -f /etc/cron.d/autozd ]; then
    rm -f /etc/cron.d/autozd
    info "已清理旧的 /etc/cron.d/autozd"
fi

# ============================================================
echo ""
HOST_IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo -e "${GREEN}============================================${NC}"
echo -e "${GREEN}  部署完成！${NC}"
echo -e "${GREEN}============================================${NC}"
echo ""
echo "  Web UI:   http://${HOST_IP}:8080"
echo "  项目目录: $PROJECT_DIR"
echo "  虚拟环境: $PROJECT_DIR/venv"
echo ""
echo "  常用命令："
echo "    systemctl status autozd          # 服务状态"
echo "    journalctl -u autozd -f          # 实时日志"
echo "    systemctl restart autozd         # 重启"
echo "    systemctl status autozd-daily.timer  # 定时扫描状态"
echo "    journalctl -u autozd-daily.service   # 扫描日志"
echo "    python3 main.py daily            # 手动扫描"
echo "    python3 main.py monthly YYYY-MM  # 对账单"
echo "    python3 main.py ui               # 前台启动（调试）"
echo ""
echo -e "${YELLOW}⚠️  如果还没配置密钥：${NC}"
echo "  vi $PROJECT_DIR/.env"
echo ""
