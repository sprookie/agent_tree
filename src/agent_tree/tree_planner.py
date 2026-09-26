"""TreePlanner —— 把一个普通任务交给模型拆解成树形计划。

这是「计划预览」能力的一环：普通文本提交后只是一个单节点，
用户可以按 D 让模型先产出一棵可预览、可确认的计划树，再决定是否执行。

设计约束：
- 只做一次 LLM 调用，输出严格限定为缩进大纲，便于用 TreeParser 解析复用；
- 任何失败都不抛给 UI，而是退回原任务并附带一条 warning。
"""

from __future__ import annotations

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from .tree_agent import _resolve_model
from .tree_parser import ParseReport, TreeParser

_SYSTEM_PROMPT = (
    "You are a task-planning assistant for a tree-shaped sub-agent system.\n"
    "Decompose the user's task into a SMALL tree of focused sub-tasks.\n"
    "Output ONLY the outline, in exactly this format:\n"
    "  <overall task>\n"
    "    - <sub-task>\n"
    "    - <sub-task>\n"
    "        - <deeper sub-task>\n"
    "Rules: use '- ' as the only marker; indent 2 spaces per level; at most 3 levels; "
    "at most 12 lines; each line under 60 characters; no numbering; no explanations; "
    "no code fences; write in the same language as the task."
)


def _content_to_text(content) -> str:
    """兼容 str 与分块 content（部分 provider 返回 list[dict]）。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "".join(parts)
    return str(content)


def _strip_code_fence(text: str) -> str:
    lines = text.strip().splitlines()
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines)


class TreePlanner:
    """用模型把单任务拆解成缩进大纲，再交给 TreeParser 解析。"""

    def __init__(self, model: str | BaseChatModel) -> None:
        self.model = self._as_model(model)

    @staticmethod
    def _as_model(model: str | BaseChatModel) -> BaseChatModel:
        resolved = _resolve_model(model)
        if isinstance(resolved, BaseChatModel):
            return resolved
        from langchain.chat_models import init_chat_model

        return init_chat_model(resolved)

    async def decompose(self, task: str) -> ParseReport:
        """返回可直接预览的解析报告；失败时退回原任务并附 warning。"""
        parser = TreeParser()
        try:
            response = await self.model.ainvoke(
                [
                    SystemMessage(content=_SYSTEM_PROMPT),
                    HumanMessage(content=f"Task:\n{task}"),
                ]
            )
            raw = _strip_code_fence(_content_to_text(response.content))
        except Exception as exc:  # 网络/模型错误都不该炸掉 UI
            report = parser.parse_report(task)
            report.warnings.insert(0, f"AI 拆解失败：{exc}")
            return report

        report = parser.parse_report(raw)
        if report.is_flat:
            fallback = parser.parse_report(task)
            fallback.warnings.append("AI 未返回可解析的层级结构，已保留原任务")
            return fallback
        report.warnings.insert(0, "由 AI 拆解生成")
        return report
