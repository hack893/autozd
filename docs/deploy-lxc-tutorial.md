# 自动账单系统 — PVE LXC 部署教程

> 目标：在 Proxmox VE (PVE) 上创建一个 LXC 容器，运行自动账单系统。
> 纯 LXC 方案，不需要 Docker。

---

## 目录

1. [环境要求](#1-环境要求)
2. [需要准备的信息](#2-需要准备的信息)
3. [部署方式 A：一键部署（推荐）](#3-部署方式-a一键部署推荐)
4. [部署方式 B：手动部署](#4-部署方式-b手动部署)
5. [部署后配置](#5-部署后配置)
6. [日常管理](#6-日常管理)
7. [备份与恢复](#7-备份与恢复)
8. [常见问题](#8-常见问题)

---

## 1. 环境要求

### PVE 宿主要求

| 项目 | 要求 |
|------|------|
| PVE 版本 | 8.x 或 9.x |
| 网络 | 容器能访问 NAS（通常同一网段） |
| 模板存储 | `local` 或 `local-lvm` 有足够空间下载模板 |

### LXC 容器推荐配置

| 项目 | 最低 | 推荐 |
|------|------|------|
| CPU | 1 核 | **2 核** |
| 内存 | 512 MB | **1 GB** |
| 硬盘 | 2 GB | **8 GB** |
| 系统 | **Debian 12** | Debian 12 |
| 特权 | **必须**（`unprivileged: 0`） | 需要挂载 NAS |

### 网络拓扑示意

```
┌─────────────────┐      ┌──────────────────┐
│   PVE 宿主机     │      │   NAS 文件服务器  │
│                  │      │   (192.168.11.50) │
│  LXC 容器(autozd)│──────│   共享目录: 打印文件 │
│  Web UI :8080    │      └──────────────────┘
└─────────────────┘
```

---

## 2. 需要准备的信息

部署前先准备好以下信息，避免中途中断：

### 2.1 NAS 信息

| 信息 | 示例值 | 说明 |
|------|--------|------|
| NAS IP 地址 | `192.168.11.50` | 文件服务器地址 |
| 共享目录名 | `打印文件` | 存放客户下单图片的共享文件夹 |
| 用户名 | `admin` | NAS 访问账号 |
| 密码 | `********` | NAS 访问密码 |

### 2.2 容器配置参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| 容器 ID | `200` | PVE 内唯一，不能冲突 |
| 容器名 | `autozd` | 自定义 |
| 内存 | `1024` MB | 建议 ≥ 1 GB |
| CPU 核数 | `2` | 建议 ≥ 2 核 |
| IP 地址 | DHCP | 也可指定静态 IP |

### 2.3 项目代码来源

有两种方式将代码放入 LXC 容器：

**方式 1：git clone（推荐）**
- 需要代码已推送到 Git 仓库（如 GitHub/Gitee）
- 在部署时输入仓库地址即可自动拉取

**方式 2：手动上传**
- 如果代码只在本地 Windows 上
- 部署脚本会提示你用 `scp` 或 `pct push` 上传

---

## 3. 部署方式 A：一键部署（推荐）

在 PVE 宿主机上直接运行，全自动创建容器并安装应用。

### 3.1 准备部署脚本

把项目代码放到 PVE 宿主机上：

```bash
# SSH 登录 PVE 宿主机
ssh root@<PVE-IP>

# 从 git 克隆整个项目
git clone <你的仓库地址> /root/autozd
cd /root/autozd
```

> 如果代码还没推送到远程仓库，可以先把本地项目用 scp 传到 PVE：
> ```bash
> # 在 Windows 上执行
> scp -r C:\Users\K-ai\autozd root@<PVE-IP>:/root/
> ```

### 3.2 执行部署

```bash
cd /root/autozd
bash scripts/deploy-pve.sh
```

### 3.3 部署过程详解

脚本会依次执行以下步骤：

#### 🟦 阶段 0：交互式信息收集

脚本会逐一提问，按提示输入即可（括号内为默认值，直接回车使用默认值）：

```
[阶段 0/6] 配置信息收集

[?] LXC 容器 ID [200]:          ← 回车使用默认 200
[?] 容器名 [autozd]:             ← 回车使用默认 autozd
[?] 内存(MB) [1024]:             ← 回车使用默认 1024
[?] CPU 核数 [2]:                ← 回车使用默认 2

以下 NAS 信息请按实际情况填写：
[?] NAS 共享路径 [//192.168.11.50/打印文件]:  ← 按实际填
[?] NAS 挂载点 [/mnt/nas/打印文件]:           ← 回车默认
[?] NAS 用户名:                              ← 输入 NAS 账号
[?] NAS 密码:                                ← 输入 NAS 密码（不回显）

[?] 项目 git 地址（留空则稍后手动传文件）:    ← 输入仓库地址或回车跳过
```

> **NAS 路径写法说明**：
> - Windows 共享路径：`\\192.168.11.50\打印文件`
> - Linux 写法（脚本要求）：`//192.168.11.50/打印文件`
> - 区别只是反斜杠换成正斜杠

#### 🟦 阶段 1：安装系统依赖（PVE 宿主）

安装 `cifs-utils`，用于挂载 Windows 共享目录。

#### 🟦 阶段 2：挂载 NAS 共享目录

将 NAS 上的客户图片目录挂载到 PVE 宿主机的 `/mnt/nas/打印文件/`。

- 自动创建挂载凭证文件 `/etc/nas-cred`（权限 600，安全保管）
- 自动写入 `/etc/fstab` 实现开机自动挂载
- 验证目录是否可读

#### 🟦 阶段 3：下载 LXC 模板

自动下载 Debian 12 模板（约 200MB，视网络情况需几分钟）。

> 如果下载慢，可以手动下载：
> ```bash
> pveam download local debian-12-standard_12.0-1_amd64.tar.zst
> ```

#### 🟦 阶段 4：创建 LXC 容器

核心创建命令（关键参数重点说明）：

```bash
pct create 200 \
  local:vztmpl/debian-12-standard_12.0-1_amd64.tar.zst \
  --storage local-lvm \
  --memory 1024 \
  --swap 512 \
  --cores 2 \
  --net0 name=eth0,bridge=vmbr0,ip=dhcp \
  --unprivileged 0 \
  --features "keyctl=1,nfs=1,cifs=1" \
  --hostname autozd
```

**❗ 两个最关键参数：**

| 参数 | 值 | 原因 |
|------|----|------|
| `--unprivileged 0` | **特权容器** | 非特权容器无法挂载 CIFS/NAS |
| `--features cifs=1` | 开启 CIFS 特性 | 允许容器内使用 CIFS 文件系统 |

#### 🟦 阶段 5：配置 LXC 容器

将 NAS 目录以只读方式挂载到容器内部：

```bash
# 在容器配置文件中添加一行
echo "mp0: /mnt/nas/打印文件,mp=/bills,ro=1" >> /etc/pve/lxc/200.conf
```

> - `mp0`：第一个挂载点
> - `mp=/bills`：容器内的路径（对应 settings.yml 中的 `bills_dir: /bills`）
> - `ro=1`：只读挂载，防止误删客户原始文件

#### 🟦 阶段 6：安装应用

- 如果提供了 git 地址 → 自动 clone 项目到 `/opt/autozd`
- 如果没有 git 地址 → 安装 Python，创建目录，提示你手动上传代码
- 最后在容器内执行 `deploy-lxc.sh`，完成全部安装

### 3.4 手动上传代码（如果没有 git 地址）

如果部署时跳过了 git 地址，脚本会打印提示：

```
========================================
项目代码需要手动上传到 LXC 容器
========================================

  # 从 Windows SCP 到 LXC（推荐）
  scp -r C:\Users\K-ai\autozd\* root@<LXC-IP>:/opt/autozd/

  或从 PVE 宿主上传：
  pct push 200 . /opt/autozd
```

> 推荐用 SCP：直接在 Windows 命令行（PowerShell 或 CMD）执行上面的 scp 命令。
> 输入密码后等待传输完成，脚本会自动继续。

---

## 4. 部署方式 B：手动部署

如果想手动一步步来，按以下步骤：

### 4.1 在 PVE 宿主上

```bash
# 1. 下载 Debian 12 模板（如果没有）
pveam update
pveam download local debian-12-standard_12.0-1_amd64.tar.zst

# 2. 创建容器
pct create 200 \
  local:vztmpl/debian-12-standard_12.0-1_amd64.tar.zst \
  --storage local-lvm \
  --memory 1024 \
  --swap 512 \
  --cores 2 \
  --net0 name=eth0,bridge=vmbr0,ip=dhcp \
  --unprivileged 0 \
  --features "keyctl=1,nfs=1,cifs=1" \
  --hostname autozd

# 3. 启动容器
pct start 200
```

### 4.2 挂载 NAS

```bash
# 在 PVE 宿主上执行

# 安装 cifs-utils
apt-get update && apt-get install -y cifs-utils

# 创建 NAS 凭证文件
cat > /etc/nas-cred <<EOF
username=你的NAS用户名
password=你的NAS密码
domain=WORKGROUP
EOF
chmod 600 /etc/nas-cred

# 创建挂载点并挂载
mkdir -p /mnt/nas/打印文件
mount -t cifs //192.168.11.50/打印文件 /mnt/nas/打印文件 \
  -o "credentials=/etc/nas-cred,iocharset=utf8,file_mode=0755,dir_mode=0755,nobrl,_netdev"

# 开机自动挂载
echo '//192.168.11.50/打印文件 /mnt/nas/打印文件 cifs credentials=/etc/nas-cred,iocharset=utf8,nobrl,_netdev 0 0' \
  >> /etc/fstab

# 配置容器挂载 NAS
echo "mp0: /mnt/nas/打印文件,mp=/bills,ro=1" >> /etc/pve/lxc/200.conf
```

### 4.3 容器内安装

```bash
# 进入容器
pct enter 200

# --- 以下在 LXC 容器内 ---

# 安装系统依赖
apt-get update
apt-get install -y python3 python3-pip python3-venv curl cifs-utils inotify-tools sqlite3

# 创建项目目录并退出
mkdir -p /opt/autozd
exit

# --- 回到 PVE 宿主 ---
# 上传项目代码
cd /root/autozd   # 你的项目目录
pct push 200 . /opt/autozd

# 再次进入容器完成安装
pct enter 200
cd /opt/autozd

# Python 虚拟环境
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# 创建运行时目录
mkdir -p data output logs tmp

# 初始化配置文件
cp .env.example .env
vi .env   # 填入 API Key

# 安装 systemd 服务
cp scripts/autozd.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable autozd
systemctl start autozd

# 安装定时任务
cp scripts/pve-crontab.cfg /etc/cron.d/autozd
chmod 644 /etc/cron.d/autozd

exit  # 退出容器
```

---

## 5. 部署后配置

### 5.1 配置密钥（必须）

```bash
pct exec 200 -- vi /opt/autozd/.env
```

至少需要配置：
```ini
DEEPSEEK_API_KEY=sk-your-key-here
```

可选配置：
```ini
FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/xxx
FEISHU_APP_ID=cli_xxx
FEISHU_APP_SECRET=xxx
```

### 5.2 确认 bills_dir 配置

```bash
pct exec 200 -- grep bills_dir /opt/autozd/config/settings.yml
```

确认输出为：
```yaml
bills_dir: /bills
```

### 5.3 重启服务

```bash
pct exec 200 -- systemctl restart autozd
```

### 5.4 验证部署

```bash
# 服务状态
pct exec 200 -- systemctl status autozd

# 检查 NAS 文件可读
pct exec 200 -- ls /bills/

# 获取 Web UI 地址
pct exec 200 -- hostname -I
# 浏览器打开 http://<IP>:8080
```

---

## 6. 日常管理

### 6.1 服务控制（常用命令）

```bash
# 查看服务状态
pct exec 200 -- systemctl status autozd

# 查看实时日志（按 Ctrl+C 退出）
pct exec 200 -- journalctl -u autozd -f

# 查看最近 50 行日志
pct exec 200 -- journalctl -u autozd -n 50 --no-pager

# 重启服务（改配置后执行）
pct exec 200 -- systemctl restart autozd
```

### 6.2 手动执行任务

```bash
# 扫描今天的文件
pct exec 200 -- bash -c "cd /opt/autozd && python3 main.py daily"

# 扫描指定日期
pct exec 200 -- bash -c "cd /opt/autozd && python3 main.py daily 2026-07-24"

# 生成月度对账单
pct exec 200 -- bash -c "cd /opt/autozd && python3 main.py monthly 2026-07"

# 检查 NAS 源路径
pct exec 200 -- bash -c "cd /opt/autozd && python3 main.py check-source"
```

### 6.3 容器管理

```bash
# 停用/启动容器（PVE 宿主执行）
pct stop 200
pct start 200

# 进入容器内部
pct enter 200

# 查看容器的 IP
pct exec 200 -- hostname -I
```

### 6.4 文件操作

```bash
# 从容器拉文件到 PVE 宿主
pct pull 200 /opt/autozd/data/autozd.db /root/backup/

# 推文件到容器
pct push 200 /root/settings.yml /opt/autozd/config/settings.yml
```

---

## 7. 备份与恢复

### 7.1 一键备份

```bash
pct exec 200 -- bash -c "cd /opt/autozd && bash scripts/backup.sh"
```

备份到 `data/backups/`，包含：
- `autozd.db` — 数据库
- `config/` — 全部配置
- `output/monthly/` — 历史对账单 PDF
- `.env` — 密钥

### 7.2 手动备份

```bash
# 打包关键数据
pct exec 200 -- bash -c "cd /opt/autozd && tar czf /tmp/autozd-backup.tar.gz data/autozd.db config/ .env output/monthly"

# 复制到 PVE 宿主
pct pull 200 /tmp/autozd-backup.tar.gz /root/
```

### 7.3 恢复

```bash
# 将备份传到容器
pct push 200 /root/autozd-backup.tar.gz /tmp/

# 解压恢复
pct exec 200 -- bash -c "cd /opt/autozd && tar xzf /tmp/autozd-backup.tar.gz"

# 重启服务
pct exec 200 -- systemctl restart autozd
```

---

## 8. 常见问题

### Q1：Debian 12 模板下载慢

```bash
# 手动下载加速
cd /var/lib/vz/template/cache/
wget https://download.proxmox.com/images/system/debian-12-standard_12.0-1_amd64.tar.zst
# 然后重新运行部署脚本即可
```

### Q2：容器启动后 NAS 挂载不上

```bash
# 检查步骤：
# 1. 在 PVE 宿主上测试 NAS 连通性
mount -t cifs //192.168.11.50/打印文件 /mnt/test -o credentials=/etc/nas-cred

# 2. 检查 LXC 配置
cat /etc/pve/lxc/200.conf | grep -E "mp0|features|unprivileged"
# 确认包含：unprivileged: 0
# 确认包含：features: keyctl=1,nfs=1,cifs=1

# 3. 重启容器
pct stop 200 && pct start 200
```

### Q3：Web UI 打不开

```bash
# 1. 服务是否在运行
pct exec 200 -- systemctl status autozd

# 2. 查看错误日志
pct exec 200 -- journalctl -u autozd -n 50 --no-pager

# 3. 端口是否监听
pct exec 200 -- ss -tlnp | grep 8080

# 4. 确认 IP 地址
pct exec 200 -- hostname -I
```

### Q4：如何修改定时扫描时间

```bash
pct exec 200 -- vi /etc/cron.d/autozd

# 默认每天 20:00 自动扫描：
# 0 20 * * * root /opt/autozd/venv/bin/python3 /opt/autozd/main.py daily

# 改完后重启 cron
pct exec 200 -- systemctl restart cron
```

### Q5：磁盘空间不足

```bash
# 查看磁盘使用
pct exec 200 -- df -h

# 清理 30 天前的日志
pct exec 200 -- bash -c "find /opt/autozd/logs -name '*.log' -mtime +30 -delete"

# 扩展容器磁盘（PVE 宿主执行）
pct resize 200 rootfs +5G
pct exec 200 -- resize2fs /dev/sda1 || true
```

---

## 附录

### A. 脚本文件说明

| 脚本 | 运行位置 | 作用 |
|------|---------|------|
| `scripts/deploy-pve.sh` | **PVE 宿主** | 一键部署总入口，自动创建 LXC→挂载 NAS→安装应用 |
| `scripts/deploy-lxc.sh` | **LXC 容器内** | 应用安装：装 Python、配置 systemd 服务、设置定时任务 |
| `scripts/autozd.service` | LXC 容器内 | systemd 服务单元文件 |
| `scripts/pve-crontab.cfg` | LXC 容器内 | 定时任务配置 |
| `scripts/backup.sh` | LXC 容器内 | 数据库和配置备份 |

### B. 端口说明

| 端口 | 用途 |
|------|------|
| `8080` | Web 管理面板 |
| `22` | SSH |
| `445` | SMB/CIFS（NAS 文件共享） |

### C. 关键路径

| 路径（容器内） | 说明 |
|---------------|------|
| `/opt/autozd/` | 项目目录 |
| `/opt/autozd/data/autozd.db` | SQLite 数据库 |
| `/opt/autozd/.env` | 密钥和环境变量 |
| `/opt/autozd/config/settings.yml` | 系统核心配置 |
| `/opt/autozd/logs/` | 日志文件 |
| `/opt/autozd/output/` | 输出文件（草稿、已确认、对账单PDF） |
| `/bills/` | 客户原始文件（NAS 只读挂载） |
| `/etc/systemd/system/autozd.service` | systemd 服务 |
| `/etc/cron.d/autozd` | 定时任务 |
