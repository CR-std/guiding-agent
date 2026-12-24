# 导游 Agent（中国境内城市自由行）

一个能通过对话了解游客需求、自主调用地图和网页工具、给出并连续修改行程的导游 Agent。

**2026-12-23：简化首版已在 [`lite/`](lite/) 落地。** 新的主实现是单 Agent + 高德官方 MCP /
Tavily 薄工具 + Streamlit；不建数据库、任务队列、CP-SAT 求解器、独立验证服务、多 Agent
或独立前后端。旧的 FastAPI/React 实现已从工作区移除，只保留当前的 lite 主实现。

## 立即打开

在 Windows PowerShell 中：

```powershell
cd lite
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

然后打开 **<http://localhost:8501>**。`lite/.env.example` 是新的配置模板；也可以直接复用
仓库根目录 `.env` 中的兼容变量（`MODEL_ID`、`MODEL_BASE_URL`、`MODEL_API_KEY`、
`AMAP_WEB_SERVICE_KEY`、`TAVILY_API_KEY`）。密钥只从环境、`.env` 或 Streamlit Secrets
读取，不打印、不落入日志。没有配置站点密钥、或设置 `LITE_BYOK_ONLY=1` 时，页面会让
访客填写自己的模型/高德/Tavily Key（BYOK，详见下文）。

应用启动后会显示当前需求摘要、对话、工具记录、已提交行程、来源和 Markdown 下载。
真实模型/高德 MCP/Tavily 的联调情况与未完成场景见
[lite/ACCEPTANCE.md](lite/ACCEPTANCE.md)。

## 云端部署（Streamlit Community Cloud）

在线运行使用 [Streamlit Community Cloud](https://share.streamlit.io)。仓库部署参数：

- Repository：`CR-std/guiding-agent`
- Branch：`master`
- Main file path：`lite/app.py`
- Python version：`3.12`

### 公开分享：访客自带 Key（推荐，部署者不消耗 API 额度）

在 Streamlit Cloud 的 **Advanced settings → Secrets** 中只放：

```toml
# 强制使用访客 Key；即使部署环境里误放了站点 Key 也不会使用
LITE_BYOK_ONLY = "1"

# 可选：给公开页面加一层访问密码
# APP_PASSWORD = "给访问者使用的密码"
```

**不要**在公开部署的 Secrets 里放 `MODEL_API_KEY`、`AMAP_MAPS_API_KEY`、
`TAVILY_API_KEY`。

访客打开页面后需要自己填：

- 模型 API Key、模型名称（模型 Base URL 固定为预设服务商，不接受任意 URL，避免 SSRF）；
- 高德 MCP Key；
- Tavily Key。

支持的模型服务预设包括 DeepSeek（本项目实测过）、Google Gemini（OpenAI 兼容）、Groq、
OpenRouter、OpenAI。除 DeepSeek 外，其他预设是否支持工具调用、中文规划质量和免费额度
都需要访客自行确认。

这些 Key 只存在当前 Streamlit 会话内存中，不写入仓库、数据库或应用日志；但访客输入的
Key 会经过部署服务器并发送给对应服务商。请访客只使用单独、可撤销、低额度的 Key；BYOK
表单中的 Key 由访客自己提供，部署者不会为其付费。

`APP_PASSWORD` 是可选访问控制，不负责防止 API 额度消耗——BYOK 模式下消耗的是访客自己
的 Key。

### 管理员自己演示（会消耗部署者 API 额度）

如果只是自己做演示，可以在 Secrets 中填站点自己的三把 Key，并不要设置
`LITE_BYOK_ONLY`：

```toml
MODEL_NAME = "deepseek-chat"
MODEL_BASE_URL = "https://api.deepseek.com"
MODEL_API_KEY = "你的模型Key"
AMAP_MAPS_API_KEY = "你的高德MCP Key"
TAVILY_API_KEY = "你的Tavily Key"
APP_PASSWORD = "演示访问密码"
```

这种模式不会显示访客 Key 表单，所有访客调用都会消耗部署者配置的 API 额度。

Streamlit Cloud 会自动读取应用目录下的 `lite/uv.lock` 安装依赖，不需要 `.env` 文件。
不要提交 `.env` 或 `.streamlit/secrets.toml`。

## 首版做什么

- 对话收集城市、日期、第1天到达的机场/火车站、酒店、人数、预算、兴趣、交通方式和必去/避开项。
- Agent 自主选择工具，不按固定的“研究→求解→解释”流水线行动。
- 高德 MCP 的只读工具：地点搜索/详情、地理编码、路线、天气；Tavily Search/Extract。
- 第 1 天从到达机场/火车站开始，先到酒店放行李；第 2 天起从酒店出发。
  最后一天有返程时到返程机场/火车站（不再回酒店），否则每天最后回酒店。
- 记录第 1 天去程到达时间、最后一天返程站点和出发时间，并用这些时间约束排程。
- 住宿只提供区域时按该区域安排，不强制挑选或确认具体酒店；天数、日期范围、返程日期
  互相冲突时先短问确认，不进入反复检索/规划。
- 纯步行不足 1 公里时，路线比较会排除含公交的方案；回答中逐段写清地铁/公交线路和上、下车站。
- 四天及以上行程按每批最多 2 天分批提交，工具按日期合并并做最终检查；Agent 不再一次生成
  整段多日 JSON。
- 单轮默认不设总时长、模型调用、工具调用或外部 API 次数上限，模型会一直运行到给出最终
  回答；单次模型/工具请求仍保留网络超时，避免连接挂死。
  极端反复循环时（默认 80 次模型调用或 900 秒）会触发的“强制收尾”：关闭工具，让模型
  基于已有信息直接回答，避免无限等待。
- `submit_plan` 内做纯 Python 基本检查：结构/来源、时间/交通、开放/预约、预算、用户约束、
  信息完整性。错误回传模型，警告保存为待核实草案。
- 同一行程内不能重复使用同一家餐厅或同一餐厅 POI（含跨天）；相邻日期的餐饮尽量换菜系。
- 同一行程内不能重复安排同一景点或同一景点 POI；晚间活动尽量换片区，不每晚都回同一片区。
- 每天最后回到酒店；默认步行 + 公交/地铁，只有用户允许才比较打车；避免长距离纯步行；
  不为了多塞景点压缩建议停留；轻微超窗作为警告而不是强行删点。
- 对话卡片与 Markdown 下载共用同一份已提交行程，来源可按 `source_ids` 翻查。
- 正式行程回答按天使用“时间：行程”的整齐列表，不使用表格；交通线路和上下车站随行说明。

## 测试与验收

```powershell
cd lite
uv run pytest
```

当前结果 **45 passed**。当前规则下的真实两日结果：82.2 秒、14 次模型调用、
45 次工具调用，第 1 天广州南站到达后先到酒店放行李，第 2 天起酒店起止；
提交中因闭馆/入场/餐厅开场检查被拒后修正成功。预算和开放信息仍有未知项，方案状态为
`needs_verification`。经验证和未验证的逐项状态见 [lite/ACCEPTANCE.md](lite/ACCEPTANCE.md)。
北京四日游分批实测：125.8 秒、65 次工具调用，按最多两天一批提交并由工具合并成
完整四天行程，最终保存为待核实草案；没有触发循环保护。
当前结论是“到达/酒店骨架和核心工具链已跑通；十二场景尚未全部验收”，
不是“全部首版验收通过”。

真实接口连通性检查：

```powershell
cd lite
uv run python smoke.py
```

## 为什么这样简化

仓库里另有一份 [开源旅游 Agent 核查](docs/OPEN_SOURCE_REFERENCES.md)：

- [TravelPlanAgent](https://github.com/kenvinZero11/TravelPlanAgent) 和
  [Travel_with_AI](https://github.com/omgyanghe/Travel_with_AI) 支持单 Agent 工具循环的
  最小骨架；
- [CrewAI trip_planner](https://github.com/crewAIInc/crewAI-examples/tree/da94a91e691e1cf5b3151416bb15b5b62729bea8/crews/trip_planner)
  的角色分工主要服务演示/预订场景；多个高星项目保持很薄的技术栈；
- [FloatTrip](https://github.com/shouzhuoshouzhuo/FloatTrip) 是本项目旧重架构之外的重型
  反例：CP-SAT、数据库、队列和 React 都有价值，但服务于更大的产品范围，不是个人首版的
  前提；
- LangChain 的 `create_agent`、高德 MCP、Tavily Search/Extract 已足以支撑首版。

因此 lite 删掉了数据库、任务队列、独立验证服务、CP-SAT 求解器、RAG、多 Agent 和
FastAPI+React 主链路；只保留一个工具循环、一组薄工具和纯 Python 检查。高德只开白名单
内的只读工具，不使用 beta 的 MCP 适配器作为运行时依赖（实现用同步的 MCP Streamable
HTTP 薄客户端）；Tavily 直接使用官方 Search/Extract HTTP 端点。详细理由见
[docs/AGENT_DESIGN.md](docs/AGENT_DESIGN.md) 与上述开源核查记录。

## 目录

```text
lite/                    新的主实现
  app.py                 Streamlit 界面
  agent.py               单 Agent 循环与运行控制
  tools.py               地图/网页/需求/提交工具
  checks.py              submit_plan 的六类基本检查
  models.py              Preferences / TripPlan / DayPlan 等
  session.py             会话状态与资源围栏
  amap_mcp.py            高德 MCP 薄客户端
  smoke.py               真实接口/模型工具调用连通性检查
  tests/                 45 个离线测试
  README.md              启动、配置、限制
  ACCEPTANCE.md          真实联调与场景验收
docs/                    当前设计、实施计划与开源依据
```

## 当前限制

- 只读规划，不替用户预约、买票、下单、唤起打车或导航。
- 会话状态只在当前浏览器进程；重启/关闭页面不恢复。
- 不承诺全局最优；场馆内步行和严格步行上限只能核对路段。
- 高德开发者 Key 有 QPS 上限，请求会按 1 秒间隔限速；超时/限流会回到模型。
- 十二个场景中仍有未真实验收项，详见 [lite/ACCEPTANCE.md](lite/ACCEPTANCE.md) 第 4 节。
