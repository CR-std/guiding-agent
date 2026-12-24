"""Streamlit entry point for the simplified guide agent."""

from __future__ import annotations

import hmac
import sys
from pathlib import Path
from urllib.parse import quote

import streamlit as st
from langchain_core.messages import AIMessage, HumanMessage

# Allow `streamlit run app.py` from either the repository root or lite/.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lite.agent import run_turn  # noqa: E402
from lite.config import (  # noqa: E402
    LiteConfig,
    load_config,
    with_visitor_credentials,
)
from lite.models import StoredPlan  # noqa: E402
from lite.session import SessionStore  # noqa: E402

WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
KIND_LABELS = {
    "visit": "游览",
    "meal": "用餐",
    "appointment": "预约/固定安排",
    "checkin": "酒店放行李/入住",
    "other": "其他",
}
MODE_LABELS = {"walk": "步行", "transit": "公交/地铁", "taxi": "打车"}

# Fixed endpoints for the public BYOK form. Do not accept a visitor-supplied
# base URL here: the server would make requests to an arbitrary URL (SSRF).
MODEL_PROVIDERS: dict[str, dict[str, str]] = {
    "DeepSeek": {
        "base_url": "https://api.deepseek.com",
        "default_model": "deepseek-chat",
        "hint": "本项目实测过的默认服务。",
    },
    "Google Gemini（OpenAI 兼容）": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "default_model": "",
        "hint": "填写 Gemini 当前支持工具调用的模型名；免费层额度以 Google 为准。",
    },
    "Groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "",
        "hint": "填写 Groq 当前支持工具调用的模型名；免费层额度以 Groq 为准。",
    },
    "OpenRouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "",
        "hint": "填写 OpenRouter 模型 ID；免费模型有额外限流。",
    },
    "OpenAI": {
        "base_url": "https://api.openai.com/v1",
        "default_model": "",
        "hint": "使用你自己的 OpenAI API Key。",
    },
}
BYOK_SECRET_WIDGET_KEYS = (
    "byok_model_key",
    "byok_amap_key",
    "byok_tavily_key",
)


def _clear_byok_form_secrets() -> None:
    for key in BYOK_SECRET_WIDGET_KEYS:
        st.session_state.pop(key, None)


@st.cache_resource
def _config():
    return load_config()


def _message_text(content) -> str:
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


def _money(minor: int | None) -> str:
    if minor is None:
        return "未知"
    return f"¥{minor / 100:.2f}"


def _map_url(item, city: str | None) -> str | None:
    if item.longitude is None or item.latitude is None:
        return None
    return (
        "https://uri.amap.com/marker?"
        f"position={item.longitude},{item.latitude}"
        f"&name={quote(item.name)}&src=guiding-agent-lite"
    )


def _expected_legs(day):
    ids = [item.item_id for item in day.items]
    if ids:
        pairs = [("start", ids[0])]
        pairs += [(ids[i], ids[i + 1]) for i in range(len(ids) - 1)]
        pairs.append((ids[-1], "end"))
    else:
        pairs = [("start", "end")]
    by_key = {(leg.from_id, leg.to_id): leg for leg in day.legs}
    return [(left, right, by_key.get((left, right))) for left, right in pairs]


def _leg_line(leg, left: str, right: str) -> str:
    if leg is None:
        return f"交通段缺失：{left} → {right}"
    mode = MODE_LABELS.get(leg.mode, leg.mode)
    bits = [f"{mode} {leg.duration_min} 分钟"]
    if leg.walk_m:
        bits.append(f"其中步行约 {leg.walk_m} 米")
    if leg.mode == "walk" and leg.distance_m:
        bits.append(f"约 {leg.distance_m} 米")
    if leg.note:
        bits.append(str(leg.note)[:80])
    return "；".join(bits)


def _show_warnings(stored: StoredPlan) -> None:
    warnings = stored.warnings
    if not warnings:
        return
    codes = sorted({issue.code for issue in warnings})
    st.warning(
        f"待核实/提醒 {len(warnings)} 项：{', '.join(codes)}。"
        "这些是基本检查发现的缺口或提醒，不代表事实已核实。"
    )
    with st.expander("查看全部待核实项", expanded=False):
        for issue in warnings:
            where = f"（{issue.day.isoformat()}）" if issue.day else ""
            st.markdown(f"- `{issue.code}` {where} {issue.message}")


def _render_budget(store: SessionStore) -> None:
    stored = store.plan
    if stored is None or stored.budget_summary is None:
        return
    summary = stored.budget_summary
    st.markdown("#### 预算")
    st.markdown(
        f"- 预算上限：{_money(summary.limit_minor)}"
        f"（{summary.basis_note or '未注明口径'}）\n"
        f"- 已知费用区间：{_money(summary.known_lower_minor)} – {_money(summary.known_upper_minor)}\n"
        f"- 是否在预算内："
        + (
            "未知（存在未核实费用）"
            if summary.within_limit is None
            else ("是（按已知费用）" if summary.within_limit else "否")
        )
    )
    if summary.unknown_cost_items:
        st.caption(
            "未核实费用：" + "、".join(summary.unknown_cost_items[:15])
            + ("等" if len(summary.unknown_cost_items) > 15 else "")
        )


def _render_sources(store: SessionStore) -> None:
    stored = store.plan
    if stored is None:
        return
    used = stored.sources
    records = [store.sources[sid] for sid in used if sid in store.sources]
    if not records:
        return
    with st.expander(f"来源（{len(records)}）", expanded=False):
        for record in records:
            if record.url:
                st.markdown(f"- `{record.source_id}` [{record.title}]({record.url}) · {record.provider}")
            else:
                st.markdown(
                    f"- `{record.source_id}` {record.title} · {record.provider}"
                    + (f" · POI `{record.provider_record_id}`" if record.provider_record_id else "")
                )


def _render_plan(store: SessionStore) -> None:
    stored = store.plan
    draft = store.plan_draft
    if draft is not None:
        saved_dates = sorted({day.date for day in draft.days})
        missing_dates = [
            day for day in store.preferences.dates if day not in saved_dates
        ]
        st.info(
            "已保存部分行程草稿（按日期分批提交）："
            + "、".join(day.isoformat() for day in saved_dates)
            + "；还缺："
            + (
                "、".join(day.isoformat() for day in missing_dates)
                if missing_dates
                else "无"
            )
            + "。请继续让我补齐剩余日期。"
        )
    if stored is None:
        if draft is None:
            st.info("还没有通过基本检查的行程。把城市、日期、人数和想玩的地方告诉我就行。")
        return
    plan = stored.plan
    if plan.preference_revision != store.preferences.revision:
        st.warning(
            f"当前行程基于旧需求版本 {plan.preference_revision}（现在是 "
            f"{store.preferences.revision}），请让我重新核对并提交。"
        )
    if stored.status == "needs_verification":
        st.warning("当前状态：待核实草案（有警告，不能声称全部事实已核实）。")
    else:
        st.success("当前状态：已完成基本检查（不等于票价、开放和预约已经全部核实）。")

    if plan.summary:
        st.markdown(plan.summary)
    _show_warnings(stored)

    st.markdown("### 当前行程")
    multi_day = len(plan.days) > 1
    for index, day in enumerate(plan.days):
        weekday = WEEKDAYS[day.date.weekday()]
        title = f"第 {index + 1} 天 · {day.date.isoformat()} {weekday}"
        st.markdown(f"#### {title}")
        st.caption(f"起点：{day.start_anchor}　→　返回：{day.end_anchor}")
        for left, right, leg in _expected_legs(day):
            if leg is not None:
                st.caption("　↳ " + _leg_line(leg, left, right))
            if left == "start" and right == "end":
                continue
            if right == "end":
                st.caption(f"　↳ 返回：{day.end_anchor}")
                continue
            item = next((i for i in day.items if i.item_id == right), None)
            if item is None:
                continue
            name = item.name
            link = _map_url(item, store.preferences.city)
            title_line = f"**{item.start.strftime('%H:%M')}–{item.end.strftime('%H:%M')} {name}**"
            badges = [KIND_LABELS.get(item.kind, item.kind)]
            if item.locked:
                badges.append("锁定")
            if item.completed:
                badges.append("已完成")
            st.markdown(title_line + " · " + " / ".join(badges) + (f" · [地图]({link})" if link else ""))
            details: list[str] = []
            if item.reason:
                details.append(item.reason)
            if item.opening_status == "known":
                if item.opening_start and item.opening_end:
                    details.append(
                        f"开放 {item.opening_start.strftime('%H:%M')}–"
                        f"{item.opening_end.strftime('%H:%M')}"
                    )
                else:
                    details.append("开放时间待补")
            if item.reservation_status == "required":
                details.append("需预约（已确认）" if item.reservation_confirmed else "需预约（未确认）")
            if item.source_ids:
                details.append("来源 " + ", ".join(item.source_ids))
            if details:
                st.caption("；".join(details))

    _render_budget(store)
    if plan.assumptions:
        with st.expander("假设与说明", expanded=False):
            for line in plan.assumptions:
                st.markdown(f"- {line}")
    _render_sources(store)


def _download_markdown(store: SessionStore) -> str:
    stored = store.plan
    if stored is None:
        return ""
    plan = stored.plan
    lines = [
        "# 导游行程",
        "",
        f"- 状态：{'待核实草案' if stored.status == 'needs_verification' else '已完成基本检查'}",
        f"- 需求版本：{plan.preference_revision}（当前 {store.preferences.revision}）",
        "",
    ]
    if plan.summary:
        lines.extend([plan.summary, ""])
    if stored.warnings:
        lines.append("## 待核实项")
        for issue in stored.warnings:
            lines.append(f"- `{issue.code}` {issue.message}")
        lines.append("")
    for day in plan.days:
        weekday = WEEKDAYS[day.date.weekday()]
        lines.extend(
            [
                f"## {day.date.isoformat()} {weekday}",
                "",
                f"- 起点：{day.start_anchor}",
                f"- 返回：{day.end_anchor}",
            ]
        )
        for left, right, leg in _expected_legs(day):
            if leg is not None:
                lines.append(f"- 交通 {left} → {right}：{_leg_line(leg, left, right)}")
            if right == "end":
                lines.append("")
                continue
            item = next((i for i in day.items if i.item_id == right), None)
            if item is None:
                continue
            lines.append(
                f"- **{item.start.strftime('%H:%M')}–{item.end.strftime('%H:%M')} "
                f"{item.name}**（{KIND_LABELS.get(item.kind, item.kind)}）"
            )
            if item.reason:
                lines.append(f"  - 理由：{item.reason}")
            if item.source_ids:
                lines.append(f"  - 来源：{', '.join(item.source_ids)}")
        lines.append("")
    if stored.budget_summary:
        summary = stored.budget_summary
        lines.extend(
            [
                "## 预算",
                "",
                f"- 预算上限：{_money(summary.limit_minor)}",
                f"- 已知费用区间：{_money(summary.known_lower_minor)} – {_money(summary.known_upper_minor)}",
                f"- 未知费用：{'、'.join(summary.unknown_cost_items) or '无'}",
                "",
            ]
        )
    if plan.assumptions:
        lines.extend(["## 假设与说明", ""])
        lines.extend(f"- {line}" for line in plan.assumptions)
        lines.append("")
    used = stored.sources
    records = [store.sources[sid] for sid in used if sid in store.sources]
    if records:
        lines.extend(["## 来源", ""])
        for record in records:
            lines.append(
                f"- `{record.source_id}` {record.title}"
                + (f" — {record.url}" if record.url else f"（{record.provider}）")
            )
        lines.append("")
    lines.append(
        "> 这是基本检查结果，不是票价、开放时间或预约的完全核实；"
        "出行前请以官方渠道为准。"
    )
    return "\n".join(lines)


def _require_password(config: LiteConfig) -> None:
    """Optional simple gate for a publicly deployed app.

    Set APP_PASSWORD in Streamlit Secrets to protect API quota. Leaving it
    unset keeps the local app behavior unchanged.
    """

    if not config.app_password or st.session_state.get("app_authenticated"):
        return
    st.title("🔒 导游 Agent")
    st.caption("这个应用设置了访问密码。")
    with st.form("app_password_form"):
        password = st.text_input("访问密码", type="password")
        submitted = st.form_submit_button("进入")
    if submitted:
        if hmac.compare_digest(password, config.app_password):
            st.session_state["app_authenticated"] = True
            st.rerun()
        st.error("密码不正确。")
    st.stop()


def _render_byok_form(base_config: LiteConfig) -> None:
    """Ask the visitor for their own credentials instead of using owner keys.

    Keys are stored only in the current Streamlit session and are never written
    to the repository, a database, or application logs.
    """

    st.title("🔑 访客自带 API Key")
    st.caption(
        "这个公开部署不提供 API 额度。请填写你自己的 Key；"
        "它们只保存在当前会话内存中，不写入仓库、数据库或应用日志。"
    )
    st.info(
        "你没有 Key 时，需要分别申请：模型 API Key、高德 MCP Key、Tavily Key。"
        "公开部署者不会使用自己的模型/地图/搜索额度。"
    )
    provider = st.selectbox(
        "模型服务",
        list(MODEL_PROVIDERS),
        key="byok_provider",
    )
    preset = MODEL_PROVIDERS[provider]
    with st.form("byok_form"):
        st.caption(f"模型 Base URL（固定）：`{preset['base_url']}`")
        model_name = st.text_input(
            "模型名称",
            value=preset["default_model"],
            placeholder="填写服务商当前支持工具调用的模型名/ID",
            key=f"byok_model_{provider}",
        )
        model_api_key = st.text_input(
            "模型 API Key",
            type="password",
            key="byok_model_key",
        )
        amap_api_key = st.text_input(
            "高德 MCP Key（AMAP_MAPS_API_KEY）",
            type="password",
            key="byok_amap_key",
        )
        tavily_api_key = st.text_input(
            "Tavily API Key",
            type="password",
            key="byok_tavily_key",
        )
        st.caption(
            "模型需要支持 OpenAI 兼容的 tool calling；"
            "除 DeepSeek 外的预设未经过本项目的完整真实验收。"
        )
        st.caption(preset["hint"])
        submitted = st.form_submit_button("进入应用")
    if not submitted:
        return

    model_name = model_name.strip()
    model_api_key = model_api_key.strip()
    amap_api_key = amap_api_key.strip()
    tavily_api_key = tavily_api_key.strip()
    missing = [
        label
        for value, label in (
            (model_name, "模型名称"),
            (model_api_key, "模型 API Key"),
            (amap_api_key, "高德 MCP Key"),
            (tavily_api_key, "Tavily API Key"),
        )
        if not value
    ]
    if missing:
        st.error("请填写：" + "、".join(missing))
        return

    visitor_config = with_visitor_credentials(
        base_config,
        model_name=model_name,
        model_base_url=preset["base_url"],
        model_api_key=model_api_key,
        amap_api_key=amap_api_key,
        tavily_api_key=tavily_api_key,
    )
    st.session_state["byok_config"] = visitor_config
    _clear_byok_form_secrets()
    st.session_state.pop("store", None)
    st.rerun()


def main() -> None:
    st.set_page_config(page_title="导游 Agent · lite", page_icon="🧭", layout="wide")
    base_config = _config()
    _require_password(base_config)
    byok_mode = base_config.byok_only or not base_config.configured
    if byok_mode:
        config = st.session_state.get("byok_config")
        if not isinstance(config, LiteConfig):
            _render_byok_form(base_config)
            st.stop()
    else:
        config = base_config
    st.title("🧭 导游 Agent")
    st.caption("一个导游 Agent + 高德地图 / 网页搜索工具；先查资料，再安排可修改的行程。")

    if byok_mode and not config.configured:
        st.error("访客 API Key 配置不完整，请重新填写。")
        st.stop()
    elif not config.configured:
        st.error(
            "还未配置真实工具密钥，无法开始。"
            "请复制 lite/.env.example 为 lite/.env，或复用仓库根目录 .env 中的同名变量；"
            "云端部署时请把同名变量放进 Streamlit Secrets。"
        )
        st.markdown(
            "- 缺：" + "；".join(config.missing_required)
            + "\n- 兼容旧根目录变量：`MODEL_ID`、`MODEL_BASE_URL`、`MODEL_API_KEY`、"
            "`AMAP_WEB_SERVICE_KEY`、`TAVILY_API_KEY`。"
        )
        st.stop()

    if "store" not in st.session_state:
        st.session_state.store = SessionStore(config)
    store: SessionStore = st.session_state.store

    with st.sidebar:
        st.header("当前需求")
        st.text(store.preferences.summary())
        if store.plan and store.plan.plan.preference_revision != store.preferences.revision:
            st.warning("当前行程基于旧需求版本。")
        st.caption(f"模型：{config.model_name}")
        if byok_mode:
            st.caption("API Key：访客自带，仅当前会话有效。")
            if st.button("更换 API Key", use_container_width=True):
                st.session_state.pop("byok_config", None)
                _clear_byok_form_secrets()
                st.session_state.pop("store", None)
                st.rerun()
        if st.button("开始新会话", use_container_width=True):
            store.reset()
            st.rerun()
        st.markdown(
            "在对话里可直接改需求，例如“改成周六”“不坐地铁”“住北京路”“下午改室内”。"
            "\n\n建议一并说明：具体日期、第1天到达的机场/火车站及时间，"
            "最后一天返程的站点和出发时间。"
        )

    for message in store.messages:
        if isinstance(message, HumanMessage):
            with st.chat_message("user"):
                st.markdown(_message_text(message.content))
        elif isinstance(message, AIMessage):
            text = _message_text(message.content).strip()
            if text:
                with st.chat_message("assistant"):
                    st.markdown(text)

    if not store.messages:
        st.info(
            "可以这样开始：**广州一日游，周六出发，2 人，预算 1500 元，住北京路附近，"
            "想看老建筑，少走路，想吃粤菜。**"
        )

    prompt = st.chat_input("说说你的城市、日期、人数、住宿和想怎么玩…")
    if prompt:
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.spinner("正在调用地图和网页资料，可能需要几十秒…"):
            try:
                run_turn(store, config, prompt)
            except Exception as exc:  # last-resort UI guard
                st.error(f"本轮未能完成：{type(exc).__name__}: {exc}")
        st.rerun()

    if store.turn_tool_logs:
        with st.expander(
            f"本轮工具记录（{len(store.turn_tool_logs)}）", expanded=False
        ):
            for log in store.turn_tool_logs:
                mark = "✓" if log.get("ok") else "!"
                st.markdown(
                    f"- {mark} **{log.get('summary')}** · {log.get('duration_ms', 0)} ms"
                )
                if log.get("error"):
                    st.caption(str(log["error"])[:300])

    st.divider()
    _render_plan(store)
    if store.plan is not None:
        filename = f"行程-{store.plan.plan.days[0].date.isoformat()}.md"
        st.download_button(
            "下载 Markdown 攻略",
            data=_download_markdown(store).encode("utf-8"),
            file_name=filename,
            mime="text/markdown",
        )
    st.caption(
        "资料来源和待核实项会随行程展示；行程不保证全局最优。"
        "本工具只读查询，不自动预订、不发起打车或导航动作。"
    )


if __name__ == "__main__":
    main()
