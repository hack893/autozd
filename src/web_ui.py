"""
兼容层 - 旧版 web_ui.py 入口
==============================
所有路由已迁移到 src.web 包。

保留此文件以兼容旧版导入:
    from src.web_ui import app  # 仍然有效

推荐使用新包:
    from src.web import app
"""

from src.web import app
