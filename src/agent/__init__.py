# src/agent - 自动账单 AGENT 子系统
"""
AGENT 模式让系统从"被动工具"变成"主动工作的数字员工"。
启动: python main.py agent
"""

from src.agent.orchestrator import BillingAgent

__all__ = ["BillingAgent"]
