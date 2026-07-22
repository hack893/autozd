#!/bin/bash
# ============================================================
# 自动账单系统 — PVE 宿主自动备份脚本
# ============================================================
# crontab 配置（/etc/cron.d/autozd-backup）：
#   0 3 * * * root /opt/autozd/scripts/backup.sh
# ============================================================
set -euo pipefail

# ---- 配置 ----
CT_ID="${CT_ID:-200}"                   # LXC 容器 ID
PROJECT_DIR="/opt/autozd"               # LXC 内项目路径
NAS_BACKUP_DIR="/mnt/nas/打印文件/.backups/autozd"
LOCAL_BACKUP_DIR="/backups/autozd"
RETENTION_DAYS=90
LOG_FILE="/var/log/autozd-backup.log"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
info()  { echo -e "${GREEN}[INFO]${NC} $(date '+%H:%M:%S') $*" | tee -a "$LOG_FILE"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $(date '+%H:%M:%S') $*" | tee -a "$LOG_FILE"; }
err()   { echo -e "${RED}[ERR]${NC} $(date '+%H:%M:%S') $*" | tee -a "$LOG_FILE" >&2; }

# ---- 检查 LXC ----
if ! pct status "$CT_ID" 2>/dev/null | grep -q "running"; then
    err "LXC $CT_ID 未运行，跳过备份"
    exit 1
fi

date_prefix=$(date +%Y%m%d_%H%M%S)
info "========== 开始备份 [$date_prefix] =========="

# ---- 备份函数 ----

backup_sqlite() {
    local dest_dir="$1"
    info "备份 SQLite 数据库..."

    pct exec "$CT_ID" -- bash -c "
        docker compose -f $PROJECT_DIR/docker-compose.yml exec -T autozd python3 -c \"
import sqlite3, shutil, os
db = '/app/data/billing.db'
backup = '/tmp/billing-backup.db'
if os.path.exists(db):
    conn = sqlite3.connect(db)
    conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    conn.close()
    conn = sqlite3.connect(db)
    bcp = sqlite3.connect(backup)
    conn.backup(bcp, pages=1000)
    bcp.close()
    conn.close()
    print('SQLite 热备完成')
else:
    print('数据库文件不存在，跳过')
" 2>/dev/null
    ' 2>/dev/null || true

    pct exec "$CT_ID" -- docker cp autozd:/tmp/billing-backup.db /tmp/ 2>/dev/null || true
    pct pull "$CT_ID" /tmp/billing-backup.db "${dest_dir}/billing.db" 2>/dev/null || true

    if [ -f "${dest_dir}/billing.db" ] && [ -s "${dest_dir}/billing.db" ]; then
        local size=$(stat -c%s "${dest_dir}/billing.db" 2>/dev/null || echo 0)
        info "  SQLite: ${size} bytes"
    else
        warn "  SQLite 备份可能不完整"
    fi
}

backup_config() {
    local dest_dir="$1"
    info "备份配置文件..."
    mkdir -p "${dest_dir}/config"
    pct pull "$CT_ID" "${PROJECT_DIR}/config/settings.yml" "${dest_dir}/config/settings.yml" 2>/dev/null || true
    pct pull "$CT_ID" "${PROJECT_DIR}/config/materials.yml" "${dest_dir}/config/materials.yml" 2>/dev/null || true
    pct pull "$CT_ID" "${PROJECT_DIR}/config/processes.yml" "${dest_dir}/config/processes.yml" 2>/dev/null || true
    info "  配置文件已备份"
}

backup_output() {
    local dest_dir="$1"
    info "备份对账单 PDF 和已确认 Excel..."
    mkdir -p "${dest_dir}/output"
    pct exec "$CT_ID" -- tar czf /tmp/output-backup.tar.gz \
        -C "${PROJECT_DIR}" output/monthly output/confirmed 2>/dev/null || true
    pct pull "$CT_ID" /tmp/output-backup.tar.gz "${dest_dir}/output/output.tar.gz" 2>/dev/null || true
    if [ -f "${dest_dir}/output/output.tar.gz" ]; then
        info "  输出文件已打包"
    fi
}

cleanup_old() {
    local dir="$1"
    find "$dir" -mindepth 1 -maxdepth 1 -type d -mtime +$RETENTION_DAYS -exec rm -rf {} \; 2>/dev/null || true
}

# ---- 执行 ----

# NAS 备份
NAS_DEST="${NAS_BACKUP_DIR}/${date_prefix}"
if mountpoint -q "/mnt/nas/打印文件" 2>/dev/null; then
    mkdir -p "$NAS_DEST"
    info "→ NAS: $NAS_DEST"
    backup_sqlite "$NAS_DEST"
    backup_config "$NAS_DEST"
    backup_output "$NAS_DEST"
    cleanup_old "$NAS_BACKUP_DIR"
else
    warn "NAS 未挂载，跳过 NAS 备份"
fi

# 本地兜底
LOCAL_DEST="${LOCAL_BACKUP_DIR}/${date_prefix}"
mkdir -p "$LOCAL_DEST"
info "→ 本地: $LOCAL_DEST"
backup_sqlite "$LOCAL_DEST"
backup_config "$LOCAL_DEST"
backup_output "$LOCAL_DEST"
cleanup_old "$LOCAL_BACKUP_DIR"

info "========== 备份完成 =========="
echo ""
echo "  NAS:   ${NAS_DEST:-N/A}"
echo "  本地:  ${LOCAL_DEST}"
echo ""
