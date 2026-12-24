# 导游 Agent（lite）

这是基于 [简化设计](../docs/AGENT_DESIGN.md) 的首版实现：**一个导游 Agent + 地图/网页工具
+ Streamlit**。不建数据库、任务队列、CP-SAT 求解器、独立验证服务、多 Agent、RAG 或
前后端双服务。旧的 FastAPI/React 实现已从工作区移除。

## 能做什么

- 用中文对话说出城市、日期、出发地点、酒店、人数、预算、兴趣、交通方式和必去/避开项。
- Agent 自主调用工具：高德 MCP（地点搜索/详情/坐标/路线/天气）、Tavily Search/Extract。
- 来源可追溯：每个活动和交通段都要求引用会话内 `source_ids`；界面和 Markdown 下载展示来源。
- `submit_plan` 每次提交做结构/来源、时间/交通、开放/预约、预算、用户约束、信息完整性检查。
- 连续修改：保留已有行程和当前需求，支持“换一个博物馆”“晚餐提前”“少走路”等修改。
- 明确区分“已完成基本检查”和“待核实草案”，不把未知当免费、全天开放或已预约。
- 默认步行 + 公交/地铁；只有用户允许时才把打车纳入比较；长距离纯步行会加舒适成本。
- 第 1 天从到达的机场/火车站（start_place）出发；若到达点与酒店不同，第一项是
  `checkin` 类型的“到酒店放行李/入住”，之后再游览；没有返程时第 1 天最后回酒店。
- 第 2 天起每天从酒店出发；最后一天有返程时到返程机场/火车站，未提供返程时每天回酒店。
- 酒店可以只提供住宿区域，不强制具体酒店；天数/日期/返程日期冲突时先追问确认。
- 记录第 1 天去程到达时间、最后一天返程站点和出发时间，并据此校验首项的到达时间、
  最后一天到站时间（机场建议预留约 2 小时、火车站约 60 分钟）。
- 纯步行不足 1 公里时，路线比较排除含公交的方案；每段地铁/公交的线路、上车站、下车站
  会进入路线结果，回答中要求逐段写明。
- 默认不设回合总时长、模型调用、工具调用或外部 API 次数上限，模型会持续运行到给出
  最终回答；单次模型/工具请求仍保留网络超时保护。
- 为防止模型陷入无限循环，默认在 80 次模型调用或 900 秒后关闭工具，强制模型基于已有
  信息给出最终回答（不会用“超时”拒绝回答）；可用 `LITE_FINALIZE_AFTER_*` 关闭或调整。
- 四天及以上行程按日期分批提交（每批最多 2 天），工具会合并并做最终检查；界面会显示
  已保存/仍缺失的日期。
- 酒店存在时每天最后回到酒店，全天行程结束锚点包含酒店名称。
- 提交后的行程回答按天使用“时间：行程”的整齐列表，不使用表格。
- 同一行程内餐厅不能重复（含跨天），相邻日期的午餐/晚餐尽量换菜系。
- 同一行程内景点/POI 不能重复；晚上不要每天都安排回同一片区。

## 启动（Windows）

要求 Python 3.12，推荐使用 `uv`：

```powershell
cd lite
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

浏览器打开 <http://localhost:8501>。`start.ps1` 会把 Streamlit 的配置目录放在
`lite/.home` 下，避免 Windows 用户目录不可写导致新会话消息丢失。如果已经同步过环境并
希望手动启动，也可以：

```powershell
cd lite
$env:USERPROFILE = "$PWD\.home"; $env:HOME = $env:USERPROFILE
.\.venv\Scripts\python.exe -m streamlit run app.py
```

密钥可以放在 `lite/.env`（从 `.env.example` 复制），也可以直接复用仓库根目录 `.env`：
后者会用 `MODEL_ID`、`MODEL_BASE_URL`、`MODEL_API_KEY`、`AMAP_WEB_SERVICE_KEY`、
`TAVILY_API_KEY` 作为兼容变量。部署到 Streamlit Community Cloud 时可以从平台的
Secrets 读取同名 TOP-LEVEL 键；密钥不打印、不写入日志。站点 Key 不完整时页面会切换到
访客自带 Key 表单，不会用假数据冒充接通。公开部署也可以选择访客自带 Key（BYOK）：
设置了
`LITE_BYOK_ONLY=1` 时，页面会要求访客自己填写模型、高德、Tavily Key；Key 只保存在当前
会话内存，不写入磁盘。不要将 BYOK 部署者的 Key 与访客 Key 混用。

必需配置：`MODEL_NAME`、`MODEL_BASE_URL`、`MODEL_API_KEY`、`AMAP_MAPS_API_KEY`
（或旧名 `AMAP_WEB_SERVICE_KEY`）、`TAVILY_API_KEY`。高德使用官方 MCP 只读工具白名单；
模型使用一个 OpenAI 兼容端点，当前实测为 DeepSeek `deepseek-chat`。

## 文件

| 文件 | 作用 |
| --- | --- |
| `app.py` | Streamlit 聊天、需求摘要、行程卡片、来源与下载 |
| `agent.py` | `create_agent` 单轮执行、可选的中间件上限、错误返回 |
| `tools.py` | 10 个薄工具：需求、地图、网页、`submit_plan` |
| `amap_mcp.py` | 高德官方 MCP 的同步 Streamable HTTP 客户端（只读白名单、限速） |
| `models.py` | `Preferences`、`TripPlan`、`DayPlan`、来源和检查结果 |
| `checks.py` | 纯 Python 的 `submit_plan` 检查 |
| `session.py` | Streamlit 会话状态、来源登记、工具/时间/外部调用围栏 |
| `prompts.py` | 系统提示词和当前需求/行程上下文 |
| `config.py` | `.env`、Streamlit Secrets 与旧变量名兼容读取 |
| `smoke.py` | 一条命令检查配置、高德 MCP、Tavily Search/Extract、模型工具调用 |
| `tests/` | 45 个检查器、工具、配置和会话测试 |
| `ACCEPTANCE.md` | 真实联调和场景验收记录 |

## 配置与运行上限

默认**不设置**回合总时长、模型调用、工具调用或外部 API 调用次数上限，模型会持续运行
到给出最终回答。单次模型请求 120 秒、单次工具请求 15 秒的网络超时仍然保留，避免连接
挂死；高德 MCP 请求仍按进程级 1 秒间隔限速。若要重新启用上限，可在 `lite/.env` 填写
`LITE_MAX_MODEL_CALLS`、`LITE_MAX_TOOL_CALLS`、`LITE_MAX_EXTERNAL_CALLS`、
`LITE_MAX_SECONDS`（空白、0、none、unlimited 表示不限）。
另外设置循环保护：达到 `LITE_FINALIZE_AFTER_MODEL_CALLS`（默认 80）或
`LITE_FINALIZE_AFTER_SECONDS`（默认 900）时，工具会被关闭，模型必须直接回答；
空白、0、none 表示关闭这个保险。

## 测试

```powershell
cd lite
uv run pytest
```

当前结果：**45 passed**。真实模型/高德 MCP/Tavily 的验收见
[ACCEPTANCE.md](./ACCEPTANCE.md)。

云端部署目标配置见根目录 [README.md](../README.md) 的 Streamlit Community Cloud 章节。

连通性冒烟检查（需要真实 Key）：

```powershell
cd lite
uv run python smoke.py
```

它会检查高德 MCP 初始化/地理编码/天气、Tavily Search/Extract 和模型原生工具调用；
不打印密钥和完整返回内容。退出码 2 表示缺 Key，1 表示某项检查失败，0 表示全部通过。

## 限制

- 只读规划，不代为预约、买票、下单、打车或导航唤起；需要预约的景点会提示“尚未确认”。
- 会话状态只在当前浏览器进程内；重启页面/服务不恢复。
- 路线不承诺全局最优；场馆内步行时间/距离目前不在路径数据内，严格步行上限只能核对路段。
- 高德账号有 QPS 限制；MCP 或搜索失败会作为工具错误回传，由 Agent 说明或调整。
- 12 个验收场景尚未全部按设计文档逐项完成，`ACCEPTANCE.md` 第 3 节列出已测与待测项。
