"""One guide agent turn with real tool feedback and explicit resource limits."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx
from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    ModelCallLimitMiddleware,
    ToolCallLimitMiddleware,
)
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_openai import ChatOpenAI

from .amap_mcp import AmapMCP, MCPError
from .config import LiteConfig
from .prompts import build_system_prompt
from .session import SessionStore
from .tools import build_tools


class _DeadlineCallback(BaseCallbackHandler):
    """Stop before a new model call if the per-turn wall-clock limit passed."""

    def __init__(self, deadline: float) -> None:
        self.deadline = deadline

    def _check(self) -> None:
        if time.monotonic() >= self.deadline:
            raise TimeoutError("本次回复时间已用完")

    def on_chat_model_start(self, *args: Any, **kwargs: Any) -> None:
        self._check()

    def on_llm_start(self, *args: Any, **kwargs: Any) -> None:
        self._check()


class _FinalizeMiddleware(AgentMiddleware):
    """Turn a pathological loop into a final answer instead of a timeout.

    The user explicitly asked not to cut off a normal answer with a total
    time/call cap. This guard only activates after an unusually large number
    of model calls or a long wall-clock period; it removes tools for one final
    call so the model must answer with the information already gathered.
    """

    def __init__(
        self,
        *,
        after_model_calls: int | None,
        after_seconds: float | None,
    ) -> None:
        super().__init__()
        self.after_model_calls = after_model_calls
        self.after_seconds = after_seconds
        self.started_at = time.monotonic()
        self.model_calls = 0
        self.triggered = False

    def wrap_model_call(self, request, handler):
        self.model_calls += 1
        over_calls = (
            self.after_model_calls is not None
            and self.model_calls >= self.after_model_calls
        )
        over_time = (
            self.after_seconds is not None
            and time.monotonic() - self.started_at >= self.after_seconds
        )
        if not self.triggered and (over_calls or over_time):
            self.triggered = True
            instruction = HumanMessage(
                content=(
                    "循环保护已触发：本回合已经进行了大量模型/工具调用，仍未收敛。"
                    "这不是 API 额度或网络超时错误；现在工具已停用，你不能再调用任何工具。"
                    "请基于当前对话中已经查到的信息，直接给用户一个中文最终回答。"
                    "说明已经确认的内容、尚未完成或待核实的部分、以及用户下一步可以"
                    "补充/确认什么；不要编造信息，不要输出工具调用或 JSON 行程。"
                )
            )
            request = request.override(
                tools=[],
                tool_choice=None,
                messages=[*request.messages, instruction],
            )
        elif self.triggered:
            request = request.override(tools=[], tool_choice=None)
        return handler(request)


@dataclass
class TurnResult:
    final_text: str
    error: str | None = None
    error_detail: str | None = None
    message_count: int = 0
    tool_call_count: int = 0


def build_chat_model(config: LiteConfig) -> ChatOpenAI:
    return ChatOpenAI(
        model=config.model_name,
        base_url=config.model_base_url,
        api_key=config.model_api_key,
        temperature=0.2,
        timeout=config.model_timeout_seconds,
        max_retries=1,
        max_tokens=8192,
        use_responses_api=False,
    )


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") in {"text", "output_text"}:
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return ""


def _final_assistant_text(messages: list[BaseMessage]) -> str:
    for message in reversed(messages):
        if isinstance(message, AIMessage):
            text = _content_text(message.content).strip()
            if text:
                return text
    return ""


def _scrub(config: LiteConfig, text: str) -> str:
    for secret in (
        config.model_api_key,
        config.amap_api_key,
        config.tavily_api_key,
    ):
        if secret:
            text = text.replace(secret, "***")
    return text


def run_turn(
    store: SessionStore,
    config: LiteConfig,
    user_text: str,
    *,
    model: ChatOpenAI | None = None,
) -> TurnResult:
    """Run one user turn. The caller-visible final text is also stored in history."""

    if not config.configured:
        raise RuntimeError("缺少模型/地图/搜索密钥，无法运行")

    store.start_turn(user_text)
    model = model or build_chat_model(config)
    system_prompt = build_system_prompt(store)
    deadline = (
        time.monotonic() + config.max_seconds
        if config.max_seconds is not None
        else None
    )
    callback = _DeadlineCallback(deadline) if deadline is not None else None
    tool_call_before = len(store.tool_logs)
    finalizer: _FinalizeMiddleware | None = None

    try:
        with AmapMCP(
            config.amap_api_key,
            url=config.amap_mcp_url,
            timeout=config.tool_timeout_seconds,
            min_interval_seconds=config.amap_min_interval_seconds,
        ) as amap, httpx.Client(timeout=config.tool_timeout_seconds) as web_client:
            tools = build_tools(store, config, amap, web_client)
            finalizer = _FinalizeMiddleware(
                after_model_calls=config.finalize_after_model_calls,
                after_seconds=config.finalize_after_seconds,
            )
            middleware = [finalizer]
            if config.max_model_calls is not None:
                middleware.append(
                    ModelCallLimitMiddleware(
                        run_limit=config.max_model_calls,
                        exit_behavior="end",
                    )
                )
            if config.max_tool_calls is not None:
                middleware.append(
                    ToolCallLimitMiddleware(
                        run_limit=config.max_tool_calls,
                        exit_behavior="end",
                    )
                )
            agent = create_agent(
                model,
                tools,
                system_prompt=system_prompt,
                middleware=middleware,
            )
            invoke_config: dict[str, Any] = {
                # LangGraph's own recursion ceiling is not a user-facing
                # response cap, but keep it far above practical usage so it
                # does not cut off normal long-running plans.
                "recursion_limit": 10_000,
            }
            if callback is not None:
                invoke_config["callbacks"] = [callback]
            result = agent.invoke(
                {"messages": store.messages},
                config=invoke_config,
            )
        messages = list((result or {}).get("messages") or [])
        if not messages:
            raise RuntimeError("模型没有返回消息")
        final_text = _final_assistant_text(messages)
        if final_text.startswith("Tool call limit reached"):
            final_text = "本轮工具调用次数达到上限，已保留查到的信息；可以让我接着完成。"
        elif final_text.startswith("Model call limits exceeded"):
            final_text = "本轮模型调用次数达到上限，已保留查到的信息；可以让我接着完成。"
        if not final_text:
            final_text = "已完成本轮处理，但模型没有生成文字说明。"
        if finalizer is not None and finalizer.triggered:
            final_text = (
                final_text.rstrip()
                + "\n\n（本回合触发了循环保护：已停止继续调用工具，"
                "以上基于目前已经查到的信息。）"
            )
        store.end_turn(messages)
        return TurnResult(
            final_text=final_text,
            message_count=len(store.messages),
            tool_call_count=max(0, len(store.tool_logs) - tool_call_before),
        )
    except Exception as exc:  # keep the conversation usable after provider errors
        detail = f"{type(exc).__name__}: {_scrub(config, str(exc))[:2000]}"
        store.last_error_detail = detail
        message = _error_text(config, exc)
        fallback = [*store.messages, AIMessage(content=message)]
        store.end_turn(fallback)
        return TurnResult(
            final_text=message,
            error=message,
            error_detail=detail,
            message_count=len(store.messages),
            tool_call_count=max(0, len(store.tool_logs) - tool_call_before),
        )


def _error_text(config: LiteConfig, exc: Exception) -> str:
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return "本次回复已超过时间上限，先保留已查到的信息；你可以继续让我接着做。"
    if isinstance(exc, MCPError):
        return "地图服务暂时不可用：" + _scrub(config, str(exc))[:300]
    text = _scrub(config, str(exc))
    if "limit" in text.lower() or "recursion" in text.lower():
        return "本次工具/模型调用达到上限，先保留已查到的信息。可以继续让我接着完成。"
    return "本轮执行失败：" + (text[:400] or type(exc).__name__)
