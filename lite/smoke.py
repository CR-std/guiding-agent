"""One-command connectivity smoke check for the lite app.

Run from lite/:
    uv run python smoke.py

It checks configuration, AMap MCP initialize/geo/weather, Tavily Search, and
whether the configured model emits at least one native tool call. It does not
print secrets or full provider payloads. Exit code 2 means missing keys,
1 means a connectivity check failed, 0 means all checks passed.
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lite.agent import build_chat_model  # noqa: E402
from lite.amap_mcp import READ_ONLY_TOOLS, AmapMCP  # noqa: E402
from lite.config import load_config  # noqa: E402


def main() -> int:
    config = load_config()
    if not config.configured:
        print("configuration: missing " + ", ".join(config.missing_required))
        return 2
    print("configuration: ok")
    failures: list[str] = []

    try:
        with AmapMCP(
            config.amap_api_key,
            url=config.amap_mcp_url,
            timeout=config.tool_timeout_seconds,
            min_interval_seconds=config.amap_min_interval_seconds,
        ) as amap:
            tools = amap.discover_tools()
            names = {str(item.get("name")) for item in tools}
            allowed = sorted(names & READ_ONLY_TOOLS)
            print(f"amap_mcp: initialize ok; read-only tools available={len(allowed)}")
            geo = amap.call_tool(
                "maps_geo", {"address": "广州塔", "city": "广州"}
            )
            geo_count = len((geo or {}).get("results") or [])
            print(f"amap_maps_geo: {'ok' if geo_count else 'empty'} ({geo_count} result)")
            if not geo_count:
                failures.append("amap maps_geo returned no result")
            weather = amap.call_tool("maps_weather", {"city": "广州"})
            forecast_count = len((weather or {}).get("forecasts") or [])
            print(
                f"amap_maps_weather: {'ok' if forecast_count else 'empty'} "
                f"({forecast_count} forecast day(s))"
            )
            if not forecast_count:
                failures.append("amap maps_weather returned no forecast")
    except Exception as exc:
        print(f"amap_mcp: failed ({type(exc).__name__})")
        failures.append("amap_mcp")

    candidate_urls: list[str] = []
    try:
        with httpx.Client(timeout=config.tool_timeout_seconds) as client:
            response = client.post(
                f"{config.tavily_base_url}/search",
                json={
                    "api_key": config.tavily_api_key,
                    "query": "广州陈家祠 开放时间 官方",
                    "max_results": 2,
                    "search_depth": "basic",
                    "include_answer": False,
                    "include_raw_content": False,
                },
                timeout=config.tool_timeout_seconds,
            )
        if response.status_code == 200:
            results = response.json().get("results") or []
            print(f"tavily_search: {'ok' if results else 'empty'} ({len(results)} result)")
            if not results:
                failures.append("tavily search returned no result")
            else:
                candidate_urls = [
                    str(item.get("url"))
                    for item in results
                    if item.get("url")
                ]
        else:
            print(f"tavily_search: failed (HTTP {response.status_code})")
            failures.append("tavily search")
    except Exception as exc:
        print(f"tavily_search: failed ({type(exc).__name__})")
        failures.append("tavily search")

    if candidate_urls:
        try:
            got_text = False
            attempted = 0
            with httpx.Client(timeout=config.tool_timeout_seconds) as client:
                for url in candidate_urls[:4]:
                    attempted += 1
                    response = client.post(
                        f"{config.tavily_base_url}/extract",
                        json={
                            "api_key": config.tavily_api_key,
                            "urls": [url],
                            "extract_depth": "basic",
                        },
                        timeout=config.tool_timeout_seconds,
                    )
                    if response.status_code != 200:
                        continue
                    documents = response.json().get("results") or []
                    if any(
                        str(item.get("raw_content") or item.get("content") or "").strip()
                        for item in documents
                    ):
                        got_text = True
                        break
            print(
                f"tavily_extract: {'ok' if got_text else 'failed'} "
                f"({attempted} URL(s) attempted)"
            )
            if not got_text:
                failures.append("tavily extract returned no text")
        except Exception as exc:
            print(f"tavily_extract: failed ({type(exc).__name__})")
            failures.append("tavily extract")
    else:
        print("tavily_extract: skipped (no search result URL)")

    @tool
    def smoke_record_city(city: str) -> str:
        """记录一次连通性测试用的城市名。"""

        return f"recorded {city}"

    try:
        model = build_chat_model(config)
        response = model.bind_tools([smoke_record_city]).invoke(
            [
                HumanMessage(
                    content=(
                        "请只调用一次 smoke_record_city，把 city 设为“广州”，"
                        "不要调用其他工具；调用后简短回答。"
                    )
                )
            ]
        )
        calls = getattr(response, "tool_calls", None) or []
        name = calls[0].get("name") if calls else None
        print(f"model_tool_call: {'ok' if name == 'smoke_record_city' else 'missing'}")
        if name != "smoke_record_city":
            failures.append("model native tool call")
    except Exception as exc:
        print(f"model_tool_call: failed ({type(exc).__name__})")
        failures.append("model native tool call")

    if failures:
        print("result: FAILED (" + ", ".join(failures) + ")")
        return 1
    print("result: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
