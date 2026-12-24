from __future__ import annotations

from langchain.agents.middleware.types import ModelRequest
from langchain_core.messages import HumanMessage

from lite.agent import _FinalizeMiddleware


def test_finalize_middleware_forces_a_tool_free_answer() -> None:
    middleware = _FinalizeMiddleware(
        after_model_calls=2,
        after_seconds=None,
    )
    request = ModelRequest(
        model=object(),
        messages=[HumanMessage(content="make a four-day plan")],
        tools=[object()],
        state={"messages": []},
        runtime=None,
    )
    seen = []

    def handler(value):
        seen.append(value)
        return "response"

    middleware.wrap_model_call(request, handler)
    assert seen[0].tools
    assert middleware.triggered is False

    middleware.wrap_model_call(request, handler)
    assert middleware.triggered is True
    assert seen[1].tools == []
    assert seen[1].tool_choice is None
    assert any(
        "循环保护已触发" in str(message.content)
        for message in seen[1].messages
        if isinstance(message, HumanMessage)
    )
