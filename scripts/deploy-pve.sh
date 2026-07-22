#!/bin/bash
# ============================================================
# 自动账单系统 — PVE 9.0 LXC + Docker 一键部署
# ============================================================
# 在 PVE 宿主的 Shell 中运行：
#   bash scripts/deploy-pve.sh
# ============================================================
set -euo pipefail

# ---- 颜色 ----
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
NC='\033[0m'; BOLD='\033[1m'

info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
err()   { echo -e "${RED}[ERR]${NC} $*" >&2; }
prompt(){ echo -en "${BOLD}[?]${NC} $*"; }

# ---- 前置检查 ----
if ! command -v pct &>/dev/null; then
    err "当前环境不是 PVE 宿主（未找到 pct 命令）"
    err "请在 PVE 宿主的 Shell 中运行此脚本"
    exit 1
fi

PVE_VERSION=$(pveversion 2>/dev/null | grep -oP '\d+\.\d+' | head -1)
info "检测到 PVE 版本: ${PVE_VERSION}"

# ---- 参数默认值 ----
CT_ID=${CT_ID:-200}
CT_NAME=${CT_NAME:-autozd}
CT_MEMORY=${CT_MEMORY:-1024}
CT_SWAP=${CT_SWAP:-512}
CT_CORES=${CT_CORES:-2}
CT_STORAGE=${CT_STORAGE:-local-lvm}
CT_IP=${CT_IP:-dhcp}
CT_BRIDGE=${CT_BRIDGE:-vmbr0}

TEMPLATE="local:vztmpl/debian-12-standard_12.0-1_amd64.tar.zst"

PROJECT_DIR="/opt/${CT_NAME}"
PROJECT_REPO=${PROJECT_REPO:-""}

NAS_SHARE=${NAS_SHARE:-"//192.168.11.50/打印文件"}
NAS_MOUNT=${NAS_MOUNT:-"/mnt/nas/打印文件"}
NAS_USER=${NAS_USER:-""}
NAS_PASS=${NAS_PASS:-""}
NAS_CRED_FILE="/etc/nas-cred"

# ============================================================
echo -e "\n${BOLD}============================================${NC}"
echo -e "${BOLD}   自动账单系统 — PVE LXC 部署${NC}"
echo -e "${BOLD}============================================${NC}\n"

# ---- Step 0: 收集信息 ----
echo -e "${BOLD}[阶段 0/7] 配置信息收集${NC}\n"

prompt "LXC 容器 ID [${CT_ID}]: "; read -r input; CT_ID=${input:-$CT_ID}
prompt "容器名 [${CT_NAME}]: "; read -r input; CT_NAME=${input:-$CT_NAME}
prompt "内存(MB) [${CT_MEMORY}]: "; read -r input; CT_MEMORY=${input:-$CT_MEMORY}
prompt "CPU 核数 [${CT_CORES}]: "; read -r input; CT_CORES=${input:-$CT_CORES}

echo ""
echo -e "${YELLOW}以下 NAS 信息请按实际情况填写：${NC}"
prompt "NAS 共享路径 [${NAS_SHARE}]: "; read -r input; NAS_SHARE=${input:-$NAS_SHARE}
prompt "NAS 挂载点 [${NAS_MOUNT}]: "; read -r input; NAS_MOUNT=${input:-$NAS_MOUNT}
prompt "NAS 用户名: "; read -r input; NAS_USER=${input:-$NAS_USER}
while [ -z "$NAS_PASS" ]; do
    prompt "NAS 密码: "; read -rs input; echo ""
    NAS_PASS=${input:-$NAS_PASS}
done

echo ""
prompt "项目 git 地址（留空则稍后手动传文件）: "; read -r input; PROJECT_REPO=${input:-$PROJECT_REPO}

# ============================================================
echo -e "\n${BOLD}[阶段 1/7] 安装系统依赖${NC}"
if ! command -v cifs-utils &>/dev/null; then
    apt-get update -qq && apt-get install -y -qq cifs-utils
    info "cifs-utils 已安装"
else
    info "cifs-utils 已存在"
fi

# ============================================================
echo -e "\n${BOLD}[阶段 2/7] 挂载 NAS 共享目录${NC}"

cat > "$NAS_CRED_FILE" <<EOF
username=$NAS_USER
password=$NAS_PASS
domain=WORKGROUP
EOF
chmod 600 "$NAS_CRED_FILE"
info "凭证文件已写入: $NAS_CRED_FILE"

mkdir -p "$NAS_MOUNT"

if mountpoint -q "$NAS_MOUNT"; then
    info "NAS 已挂载在 $NAS_MOUNT"
else
    mount -t cifs "$NAS_SHARE" "$NAS_MOUNT" \
        -o "credentials=${NAS_CRED_FILE},iocharset=utf8,file_mode=0755,dir_mode=0755,nobrl,_netdev"
    info "NAS 已挂载: $NAS_SHARE → $NAS_MOUNT"
fi

if ! ls "$NAS_MOUNT"/*/ &>/dev/null 2>&1; then
    warn "NAS 目录为空或不可读，请检查路径和权限"
    prompt "继续部署？(y/N): "; read -r cont
    [[ "$cont" =~ ^[Yy]$ ]] || exit 1
else
    info "NAS 访问正常"
fi

FSTAB_ENTRY="$NAS_SHARE $NAS_MOUNT cifs credentials=${NAS_CRED_FILE},iocharset=utf8,nobrl,_netdev 0 0"
if ! grep -q "$NAS_SHARE" /etc/fstab 2>/dev/null; then
    echo "$FSTAB_ENTRY" >> /etc/fstab
    info "fstab 已添加开机自动挂载"
fi

# ============================================================
echo -e "\n${BOLD}[阶段 3/7] 准备 LXC 模板${NC}"
if ! pveam list "$CT_STORAGE" 2>/dev/null | grep -q "debian-12"; then
    info "正在下载 Debian 12 模板..."
    pveam update
    pveam download "$CT_STORAGE" "debian-12-standard_12.0-1_amd64.tar.zst"
    info "模板下载完成"
else
    info "Debian 12 模板已存在"
fi

# ============================================================
echo -e "\n${BOLD}[阶段 4/7] 创建 LXC 容器${NC}"

if pct list 2>/dev/null | grep -q "^$CT_ID "; then
    warn "容器 $CT_ID 已存在，跳过创建"
else
    info "创建容器 $CT_ID ..."
    pct create "$CT_ID" "$TEMPLATE" \
        --storage "$CT_STORAGE" \
        --memory "$CT_MEMORY" \
        --swap "$CT_SWAP" \
        --cores "$CT_CORES" \
        --net0 "name=eth0,bridge=${CT_BRIDGE},ip=${CT_IP}" \
        --unprivileged 0 \
        --features "nesting=1" \
        --hostname "$CT_NAME"
    info "容器创建完成"
fi

# ============================================================
echo -e "\n${BOLD}[阶段 5/7] 配置 LXC 容器${NC}"

LXC_CONF="/etc/pve/lxc/${CT_ID}.conf"

if ! grep -q "^mp0:" "$LXC_CONF" 2>/dev/null; then
    echo "mp0: ${NAS_MOUNT},mp=/bills" >> "$LXC_CONF"
    info "NAS bind mount 已添加到 LXC 配置"
else
    info "NAS bind mount 已存在"
fi

info "启动容器 ${CT_ID}..."
pct start "$CT_ID" 2>/dev/null || true
sleep 3

if ! pct status "$CT_ID" | grep -q "running"; then
    err "容器启动失败，请检查: pct start $CT_ID"
    exit 1
fi
info "容器运行中"

# ============================================================
echo -e "\n${BOLD}[阶段 6/7] 容器内安装 Docker${NC}"

pct exec "$CT_ID" -- bash -c "
    set -e
    if command -v docker &>/dev/null; then
        echo 'Docker 已安装'
        exit 0
    fi
    apt-get update -qq
    apt-get install -y -qq curl ca-certificates
    curl -fsSL https://get.docker.com | bash
    apt-get install -y -qq docker-compose-plugin
    echo 'Docker 安装完成'
"

pct exec "$CT_ID" -- apt-get install -y -qq curl
info "Docker 安装完成"

# ============================================================
echo -e "\n${BOLD}[阶段 7/7] 部署项目${NC}"

if [ -n "$PROJECT_REPO" ]; then
    pct exec "$CT_ID" -- bash -c "
        set -e
        apt-get install -y -qq git
        if [ -d '$PROJECT_DIR' ]; then
            cd '$PROJECT_DIR' && git pull
        else
            git clone '$PROJECT_REPO' '$PROJECT_DIR'
        fi
    "
    info "项目已从 git clone: ${PROJECT_REPO}"
else
    echo ""
    warn "========================================"
    warn "项目代码需要手动上传到 LXC 容器"
    warn "========================================"
    echo ""
    LXC_IP=$(pct exec "$CT_ID" -- hostname -I 2>/dev/null | awk '{print $1}')
    echo "  # 在容器内创建目录"
    echo "  pct exec ${CT_ID} -- mkdir -p ${PROJECT_DIR}"
    echo ""
    echo "  # 从 Windows 传到 LXC（替换 IP 为实际值）"
    echo "  scp -r C:\\Users\\K-ai\\autozd\\* root@${LXC_IP}:${PROJECT_DIR}/"
    echo ""
    echo "  # 或传到 PVE 宿主后再 push 进 LXC"
    echo "  pct push ${CT_ID} /path/to/autozd ${PROJECT_DIR}"
    echo ""
    prompt "项目文件已上传？(y/N): "; read -r input
    if [[ ! "$input" =~ ^[Yy]$ ]]; then
        warn "部署中断，上传项目后执行："
        echo "  pct exec ${CT_ID} -- bash ${PROJECT_DIR}/scripts/deploy-inside.sh"
        exit 0
    fi
fi

# ---- 容器内构建并启动 ----
info "构建 Docker 镜像并启动..."
pct exec "$CT_ID" -- bash -c "
    set -e
    cd '${PROJECT_DIR}'

    if [ ! -f .env ] && [ -f .env.example ]; then
        cp .env.example .env
        echo '已从 .env.example 创建 .env，请修改其中的密钥'
    fi

    mkdir -p data output logs
    docker compose up -d --build
"

# ---- 验证 ----
echo -e "\n${BOLD}============================================${NC}"
echo -e "${BOLD}  部署完成！${NC}"
echo -e "${BOLD}============================================${NC}"

LXC_IP=$(pct exec "$CT_ID" -- hostname -I 2>/dev/null | awk '{print $1}')
CONTAINER_STATUS=$(pct exec "$CT_ID" -- docker ps --filter name=autozd --format '{{.Status}}' 2>/dev/null)

echo ""
info "LXC 容器:   ${CT_NAME} (ID: ${CT_ID})"
info "Web UI:     http://${LXC_IP}:8080"
info "容器状态:   ${CONTAINER_STATUS:-检查中...}"

echo ""
echo -e "${BOLD}常用管理命令：${NC}"
echo "  pct exec ${CT_ID} -- docker compose -f ${PROJECT_DIR}/docker-compose.yml ps"
echo "  pct exec ${CT_ID} -- docker compose -f ${PROJECT_DIR}/docker-compose.yml logs -f"
echo "  pct exec ${CT_ID} -- docker compose -f ${PROJECT_DIR}/docker-compose.yml exec autozd python main.py daily"
echo "  pct exec ${CT_ID} -- docker compose -f ${PROJECT_DIR}/docker-compose.yml exec autozd bash"
echo "  pct exec ${CT_ID} -- docker compose -f ${PROJECT_DIR}/docker-compose.yml restart"
echo ""
echo "---"
echo -e "${YELLOW}⚠️  别忘了：${NC}"
echo "  1. 修改 .env 中的 DEEPSEEK_API_KEY、飞书密钥"
echo "  2. 确认 config/settings.yml 中的 bills_dir = /bills"
echo "  3. 设置 PVE 宿主 crontab 定时扫描（可选）"
echo ""
