#!/bin/bash
# ============================================================
# 自动账单系统 — LXC 自动备份脚本
# ============================================================
# 运行方式（二选一）：
#
# 1. LXC 容器内（推荐，由 crontab 自动调用）：
#      bash /opt/autozd/scripts/backup.sh
#
# 2. PVE 宿主上（手动备份 LXC 容器）：
#      CT_ID=200 bash /opt/autozd/scripts/backup.sh
# ============================================================
set -euo pipefail

# ---- 配置 ----
PROJECT_DIR="/opt/autozd"
NAS_BACKUP_DIR="/mnt/nas/打印文件/.backups/autozd"
LOCAL_BACKUP_DIR="/backups/autozd"
RETENTION_DAYS=90
LOG_FILE="${PROJECT_DIR}/logs/backup.log"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
info()  { echo -e "${GREEN}[INFO]${NC} $(date '+%H:%M:%S') $*" | tee -a "$LOG_FILE"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $(date '+%H:%M:%S') $*" | tee -a "$LOG_FILE"; }
err()   { echo -e "${RED}[ERR]${NC} $(date '+%H:%M:%S') $*" | tee -a "$LOG_FILE" >&2; }

# ---- 检测运行模式 ----
if command -v pct &>/dev/null && [ -n "${CT_ID:-}" ]; then
    MODE="host"
    info "运行模式: PVE 宿主 → LXC ${CT_ID}"
else
    MODE="lxc"
    info "运行模式: LXC 容器内"
fi

date_prefix=$(date +%Y%m%d_%H%M%S)
info "========== 开始备份 [$date_prefix] =========="

# ---- 备份函数 ----

backup_sqlite() {
    local dest_dir="$1"
    info "备份 SQLite 数据库..."

    if [ "$MODE" = "lxc" ]; then
        python3 -c "
import sqlite3, os
db_path = '${PROJECT_DIR}/data/bills.db'
backup_path = '/tmp/bills-backup.db'
if os.path.exists(db_path):
    source = sqlite3.connect(db_path)
    source.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    dest = sqlite3.connect(backup_path)
    source.backup(dest, pages=1000)
    dest.close(); source.close()
    print('SQLite 热备完成')
else:
    print('数据库文件不存在，跳过')
" 2>/dev/null
        cp /tmp/bills-backup.db "${dest_dir}/bills.db" 2>/dev/null || true
        rm -f /tmp/bills-backup.db
    else
        pct exec "$CT_ID" -- python3 -c "
import sqlite3, os
db = '${PROJECT_DIR}/data/bills.db'
if os.path.exists(db):
    c = sqlite3.connect(db)
    c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    b = sqlite3.connect('/tmp/bills-backup.db')
    c.backup(b, pages=1000)
    b.close(); c.close()
" 2>/dev/null || true
        pct pull "$CT_ID" /tmp/bills-backup.db "${dest_dir}/bills.db" 2>/dev/null || true
    fi

    if [ -f "${dest_dir}/bills.db" ] && [ -s "${dest_dir}/bills.db" ]; then
        local size=$(stat -c%s "${dest_dir}/bills.db" 2>/dev/null || stat -f%z "${dest_dir}/bills.db" 2>/dev/null || echo 0)
        info "  SQLite: ${size} bytes"
    else
        warn "  SQLite 备份为空或不存在"
    fi
}

backup_config() {
    local dest_dir="$1"
    info "备份配置文件..."
    mkdir -p "${dest_dir}/config"
    local configs=("settings.yml" "materials.yml" "processes.yml")
    for cfg in "${configs[@]}"; do
        if [ "$MODE" = "host" ]; then
            pct pull "$CT_ID" "${PROJECT_DIR}/config/${cfg}" "${dest_dir}/config/${cfg}" 2>/dev/null || true
        else
            [ -f "${PROJECT_DIR}/config/${cfg}" ] && cp "${PROJECT_DIR}/config/${cfg}" "${dest_dir}/config/${cfg}" || true
        fi
    done
    # .env（副本，不含敏感信息也可以备份）
    if [ "$MODE" = "host" ]; then
        pct pull "$CT_ID" "${PROJECT_DIR}/.env" "${dest_dir}/config/.env" 2>/dev/null || true
    else
        [ -f "${PROJECT_DIR}/.env" ] && cp "${PROJECT_DIR}/.env" "${dest_dir}/config/.env" || true
    fi
    info "  配置文件已备份"
}

backup_output() {
    local dest_dir="$1"
    info "备份对账单和已确认 Excel..."
    mkdir -p "${dest_dir}/output"
    local src_dirs="output/monthly output/confirmed"
    if [ "$MODE" = "host" ]; then
        pct exec "$CT_ID" -- tar czf /tmp/output-backup.tar.gz -C "${PROJECT_DIR}" $src_dirs 2>/dev/null || true
        pct pull "$CT_ID" /tmp/output-backup.tar.gz "${dest_dir}/output/output.tar.gz" 2>/dev/null || true
    else
        tar czf /tmp/output-backup.tar.gz -C "${PROJECT_DIR}" $src_dirs 2>/dev/null || true
        cp /tmp/output-backup.tar.gz "${dest_dir}/output/" 2>/dev/null || true
    fi
    if [ -f "${dest_dir}/output/output.tar.gz" ]; then
        info "  输出文件已打包"
        rm -f /tmp/output-backup.tar.gz
    fi
}

cleanup_old() {
    local dir="$1"
    if [ -d "$dir" ]; then
        find "$dir" -mindepth 1 -maxdepth 1 -type d -mtime +$RETENTION_DAYS -exec rm -rf {} \; 2>/dev/null || true
        info "  已清理 ${RETENTION_DAYS} 天前的旧备份"
    fi
}

# ---- 执行备份 ----

# NAS 备份
NAS_DEST="${NAS_BACKUP_DIR}/${date_prefix}"
if [ -d "/mnt/nas/打印文件" ] 2>/dev/null; then
    mkdir -p "$NAS_DEST"
    info "→ NAS: $NAS_DEST"
    backup_sqlite "$NAS_DEST"
    backup_config "$NAS_DEST"
    backup_output "$NAS_DEST"
    cleanup_old "$NAS_BACKUP_DIR"
else
    warn "NAS 目录不可用，跳过 NAS 备份"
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
