FROM python:3.13-slim

LABEL description="自动账单系统 - PVE LXC production"
LABEL version="2.0"
LABEL maintainer="autozd"

# ===== 系统依赖 =====
# cifs-utils 不需要：NAS 在 LXC 层挂载，不穿透到容器
RUN apt-get update && apt-get install -y --no-install-recommends \
    inotify-tools \
    curl \
    && rm -rf /var/lib/apt/lists/*

# ===== 非 root 用户（安全） =====
RUN groupadd -r autozd && useradd -r -g autozd -d /app -s /sbin/nologin autozd

WORKDIR /app

# ===== Python 依赖（利用 Docker 缓存层） =====
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ===== 应用代码 =====
COPY . .

# ===== 运行时目录（容器启动时映射卷） =====
RUN mkdir -p /app/data /app/output /app/logs && \
    chown -R autozd:autozd /app

# ===== 入口脚本 =====
COPY docker-entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

# ===== 健康检查 =====
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -sf http://localhost:8080/ || exit 1

EXPOSE 8080

USER autozd

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["ui"]
