"""A thin synchronous client for the official AMap Streamable HTTP MCP.

Only the read-only tools whitelisted here are exposed to the agent. The API
key is sent as a query parameter (AMap's documented scheme) and is redacted
from any error text.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import httpx

READ_ONLY_TOOLS = frozenset(
    {
        "maps_geo",
        "maps_text_search",
        "maps_search_detail",
        "maps_around_search",
        "maps_direction_walking",
        "maps_direction_transit_integrated",
        "maps_direction_driving",
        "maps_weather",
    }
)

# AMap developer keys can enforce a low QPS. Serialising requests through a
# process-wide minimum interval is cheaper than letting the model retry burst
# failures. One request per second is still comfortably inside a 30-call cap.
_THROTTLE_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0


class MCPError(RuntimeError):
    pass


class AmapMCP:
    def __init__(
        self,
        api_key: str,
        *,
        url: str = "https://mcp.amap.com/mcp",
        timeout: float = 15.0,
        min_interval_seconds: float = 1.0,
    ) -> None:
        if not api_key:
            raise MCPError("缺少 AMAP_MAPS_API_KEY / AMAP_WEB_SERVICE_KEY")
        self._api_key = api_key
        self._url = url
        self._timeout = timeout
        self._min_interval_seconds = max(0.0, min_interval_seconds)
        self._client = httpx.Client(timeout=timeout)
        self._session_id: str | None = None
        self._initialized = False
        self._id = 0
        self._tools: set[str] | None = None

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "AmapMCP":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _redact(self, text: str) -> str:
        return text.replace(self._api_key, "***") if self._api_key else text

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _post(
        self,
        payload: dict[str, Any],
        *,
        timeout: float | None = None,
    ) -> httpx.Response:
        global _LAST_REQUEST_AT
        with _THROTTLE_LOCK:
            wait = _LAST_REQUEST_AT + self._min_interval_seconds - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _LAST_REQUEST_AT = time.monotonic()
        timeout = timeout or self._timeout
        try:
            response = self._client.post(
                self._url,
                params={"key": self._api_key},
                json=payload,
                headers=self._headers(),
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise MCPError("高德 MCP 请求超时") from exc
        except httpx.HTTPError as exc:
            raise MCPError(f"高德 MCP 连接失败：{self._redact(str(exc))[:200]}") from exc
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self._session_id = session_id
        response_text = self._redact(response.text or "")
        if response.status_code >= 400:
            raise MCPError(
                f"高德 MCP HTTP {response.status_code}：{response_text[:300]}"
            )
        return response

    @staticmethod
    def _decode_response(response: httpx.Response) -> dict[str, Any]:
        content_type = response.headers.get("content-type", "").lower()
        text = response.text or ""
        if "text/event-stream" in content_type:
            # Streamable HTTP can answer a POST with SSE. Find the JSON-RPC
            # frame carrying the result.
            for line in text.splitlines():
                if not line.startswith("data:"):
                    continue
                candidate = line[5:].strip()
                if not candidate:
                    continue
                try:
                    parsed = json.loads(candidate)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict) and ("result" in parsed or "error" in parsed):
                    return parsed
            raise MCPError("高德 MCP 返回了无法解析的 SSE 响应")
        try:
            parsed = response.json()
        except ValueError as exc:
            raise MCPError(f"高德 MCP 返回非 JSON：{text[:300]}") from exc
        if not isinstance(parsed, dict):
            raise MCPError("高德 MCP 返回了非对象响应")
        return parsed

    def _rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
        notification: bool = False,
    ) -> dict[str, Any] | None:
        self._id += 1
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
        }
        if not notification:
            payload["id"] = self._id
        response = self._post(payload, timeout=timeout)
        if notification:
            return None
        message = self._decode_response(response)
        if message.get("error"):
            error = message["error"]
            raise MCPError(
                f"高德 MCP 错误：{error.get('message') or error}"
            )
        return message

    def initialize(self, *, timeout: float | None = None) -> None:
        if self._initialized:
            return
        message = self._rpc(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "guiding-agent-lite", "version": "0.1"},
            },
            timeout=timeout,
        )
        if not message or "result" not in message:
            raise MCPError("高德 MCP 初始化失败")
        self._rpc("notifications/initialized", {}, notification=True, timeout=timeout)
        self._initialized = True

    def discover_tools(self, *, timeout: float | None = None) -> list[dict[str, Any]]:
        self.initialize(timeout=timeout)
        message = self._rpc("tools/list", {}, timeout=timeout)
        tools = ((message or {}).get("result") or {}).get("tools") or []
        self._tools = {str(tool.get("name")) for tool in tools if tool.get("name")}
        return tools

    def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        if name not in READ_ONLY_TOOLS:
            raise MCPError(f"未开放或未知的高德 MCP 工具：{name}")
        self.initialize(timeout=timeout)
        message = self._rpc(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
            timeout=timeout,
        )
        result = (message or {}).get("result") or {}
        if result.get("isError"):
            text = _content_text(result) or "未知错误"
            raise MCPError(f"高德 MCP 工具 {name} 返回错误：{text[:400]}")
        content = result.get("content") or []
        text = _content_text(result)
        if not text:
            return content
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text


def _content_text(result: dict[str, Any]) -> str:
    parts: list[str] = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(str(item.get("text") or ""))
    return "\n".join(part for part in parts if part).strip()
