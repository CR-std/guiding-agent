# 开源项目与接口依据

核查日期：2026-11-24。方法：读取固定提交的源码、目录和许可证，再核对服务与框架官方文档。**没有在本机运行下列外部项目，也没有调用付费 API。** 小型示例可证明实现方式，不能据此推断稳定性、搜索质量或生产成熟度。

## 1. TravelPlanAgent：主循环参考

- 仓库：[kenvinZero11/TravelPlanAgent](https://github.com/kenvinZero11/TravelPlanAgent)
- 检查提交：`e0e356c5694c79b487f749001d4a789e5fce98dc`。
- 核心文件：[app.py](https://github.com/kenvinZero11/TravelPlanAgent/blob/e0e356c5694c79b487f749001d4a789e5fce98dc/app.py#L97)。
- 许可证：[MIT](https://github.com/kenvinZero11/TravelPlanAgent/blob/e0e356c5694c79b487f749001d4a789e5fce98dc/LICENSE)。

源码中的 `process_with_real_mcp` 获取 MCP 工具 schema，发送给模型；模型选择 tool_calls，程序执行调用，把结果以 role=tool 和对应 tool_call_id 放回 messages，再让模型继续，最多 10 轮。这是本方案采用单 Agent 循环的直接依据。

它也包含 FastAPI 界面、JSON 解析、行程后的路线处理及 C 程序等组件。这些不构成我们首版的必要条件，不整体移植。特别是按最终景点顺序补查相邻交通，不等于 Agent 根据交通结果重新安排景点；新版要求反馈真正回到规划过程。

## 2. Travel_with_AI：最小组装参考

- 仓库：[omgyanghe/Travel_with_AI](https://github.com/omgyanghe/Travel_with_AI)
- 检查提交：`c212507f6aad44893c08bc749c38f8d046e4fb5b`。
- 实际代码：[test/amap_mcp_test.py](https://github.com/omgyanghe/Travel_with_AI/blob/c212507f6aad44893c08bc749c38f8d046e4fb5b/test/amap_mcp_test.py)。
- 许可证：[Apache-2.0](https://github.com/omgyanghe/Travel_with_AI/blob/c212507f6aad44893c08bc749c38f8d046e4fb5b/LICENSE)。

脚本使用 ChatOpenAI 兼容端点、MultiServerMCPClient 和 create_agent，加载地图工具后提交旅游问题。借鉴的是“模型 + 现成工具 + 框架循环”的小型骨架。

在该提交的实际文件中，主要是说明、配置示例与测试脚本；README 展示的完整多角色业务目录并未落地，不能把 README 的愿景当成已经实现。脚本使用的 uvx MCP 包、清除全局代理的做法和旧适配器 API 均不直接照搬。

## 3. CrewAI 官方 trip_planner：联网调查参考

- 示例：[crews/trip_planner](https://github.com/crewAIInc/crewAI-examples/tree/da94a91e691e1cf5b3151416bb15b5b62729bea8/crews/trip_planner)。
- 检查提交：`da94a91e691e1cf5b3151416bb15b5b62729bea8`。
- 已读：[main.py](https://github.com/crewAIInc/crewAI-examples/blob/da94a91e691e1cf5b3151416bb15b5b62729bea8/crews/trip_planner/main.py)、[trip_agents.py](https://github.com/crewAIInc/crewAI-examples/blob/da94a91e691e1cf5b3151416bb15b5b62729bea8/crews/trip_planner/trip_agents.py)、[tools/search_tools.py](https://github.com/crewAIInc/crewAI-examples/blob/da94a91e691e1cf5b3151416bb15b5b62729bea8/crews/trip_planner/tools/search_tools.py)。

main.py 创建城市选择、当地专家、行程顾问和三个任务；角色配置包含网页搜索与阅读工具。search_tools.py 实际调用 Serper 搜索接口，并向模型返回标题、链接、摘要。

借鉴“用搜索 API 查资料”，不照搬角色数量。我们的用户通常已确定国内目的地，一个 Agent 足以承担这些工具调用。此次未确认 examples 仓库适用的明确许可证，故只作设计比较，不复制其代码，也不把 CrewAI 框架自身的许可证套用到示例仓库。

## 4. 现行官方接口与更新点

| 依据 | 核实内容 | 对实施的影响 |
| --- | --- | --- |
| [LangChain Agents](https://docs.langchain.com/oss/python/langchain/agents) | create_agent 组织模型与工具循环 | 使用现成循环，不自建复杂业务图 |
| [LangChain MCP](https://docs.langchain.com/oss/python/langchain/mcp) | 当前接口为 MCPAdapter，发现工具后可交给 create_agent | 使用 langchain[mcp]，锁定兼容依赖 |
| [官方迁移说明](https://docs.langchain.com/oss/python/migrate/langchain-mcp-adapters) | 旧独立适配包迁入 langchain.mcp；新接口当前为 beta | 先做连接冒烟，不混用新旧教程 |
| [旧适配器仓库](https://github.com/langchain-ai/langchain-mcp-adapters) | README 声明不再积极维护 | 不把参考项目旧依赖直接当成新项目默认依赖 |
| [高德 MCP 快速接入](https://lbs.amap.com/api/mcp-server/gettingstarted) | 提供 Streamable HTTP 和 Node.js I/O，官方推荐前者 | 首版连接远端 MCP，不额外启动自建地图服务 |
| [高德 MCP 能力说明](https://lbs.amap.com/api/mcp-server/summary) | 提供位置、地点、路线、天气等能力 | 实际字段和权限仍需用账号探测；不假设能查任意日期天气或预约余票 |
| [Tavily Python SDK](https://docs.tavily.com/sdk/python/reference) | 提供 Search、Extract 和异步客户端 | 直接使用搜索与正文读取，不自建爬虫 |
| [DeepSeek 工具调用](https://api-docs.deepseek.com/guides/tool_calls) | 模型可产生工具调用，由应用执行并反馈 | 接入时验证所选型号和框架消息格式 |

本方案的单 Agent、Streamlit、本地会话状态及六类基础检查，是针对当前产品范围的设计选择；并非这些开源项目共同规定的“行业标准”。

## 5. 如何使用参考代码

优先自己实现小规模业务逻辑，采用官方 SDK。确需复制已有代码时保留对应许可证和归属信息，并核对所复制文件适用范围。只借鉴已看到的实现，不复制硬编码密钥、作者机器路径、固定演示坐标或过时依赖。

事实来源检查与接口可用性是两回事：源码存在不代表本地能运行；服务文档存在不代表目标账号已开通；自动测试通过不代表真实联网完成。实施报告分别记录这三种状态。

## 6. 2026-12-23 复查：成熟度、反例与 lite 的选择

此次复查没有运行外部仓库，也没有据此宣称它们达到生产质量。Star 数是
2026-12-23 的 GitHub 页面/API 快照。原有固定 commit 记录保留；以下几项更新了
对参考项目的判断。

- **参考项目的成熟度有限**：TravelPlanAgent、Travel_with_AI 都是很小的个人仓库；
  CrewAI 官方 trip_planner 所在的 examples 仓库已归档且没有 LICENSE；因此它们适合
  验证“单 Agent + 工具循环 + 官方接口”的写法，不适合当作成熟生产框架来引用。
- **Travel_with_AI 的 README 已变化**：当前 README 写成 Orchestrator + Researcher
  两个 Agent，实际代码仍主要是测试脚本，未见 README 描述的完整 `src/` 业务目录。
  它仍然支持“模型 + 现成工具 + 框架循环”的骨架；但新项目没有采用旧适配器 API。
- **LangChain 的接口变化**：`create_agent` 仍可用；当前 MCP 入口是 beta 的
  `langchain.mcp` / `MCPAdapter`，旧 `langchain-mcp-adapters` 仓库已归档。LangChain
  文档要求显式设置循环/调用上限，默认递归上限不应直接依赖。见
  [LangChain Agents](https://docs.langchain.com/oss/python/langchain/agents) 与
  [LangChain MCP](https://docs.langchain.com/oss/python/langchain/mcp)。
- **高德 MCP 的能力范围**：当前工具表除了地点/路线/天气，还包含唤醒导航、唤起打车、
  生成专属地图等动作型工具。因此 lite 只启用只读白名单，不把整个服务器自动交给
  模型；入口仍为 `https://mcp.amap.com/mcp?key=...`，key 只在请求参数中发送并脱敏。

### 6.1 额外的开源对照

| 项目 | 观察 | 对本项目的意义 |
| --- | --- | --- |
| [FloatTrip](https://github.com/shouzhuoshouzhuo/FloatTrip) | 85★；ReAct 主 Agent + LangGraph 规划/修改子图 + OR-Tools CP-SAT + FastAPI/React/SQLite + 队列/重放/取消；直接用高德 REST | 与本项目旧实现最接近的**重型反例**。它不是错误，而是为更大的产品范围服务；首版不需要这些分量 |
| [nirbar1985/ai-travel-agent](https://github.com/nirbar1985/ai-travel-agent) | 814★；LangGraph、多 LLM、航班/酒店/邮件确认、SerpApi、Streamlit | 高星项目也可以很薄；多 Agent 与人在回路主要服务预订事务，不是查资料和排一日游的前提 |
| [Azure-Samples/azure-ai-travel-agents](https://github.com/Azure-Samples/azure-ai-travel-agents) | 485★；多 Agent、多语言 MCP server、容器与可观测性 | 企业级展示方案，不能作为个人首版的复杂度基准 |
| [SWUSTcyt/langchain-travel-agent](https://github.com/SWUSTcyt/langchain-travel-agent) | 41★；LangChain 1.x + 高德 MCP + Gradio，单轮工具调用、限制工具数 | 支持“少工具、单 Agent、真实 MCP”的最小路径 |
| [VoyageAI Travel Planner](https://github.com/shk0224/VoyageAI-MultiAgent-Travel-Planner) | 规则验证器，失败后只重试一次；数据库为可选 checkpointer | 验证可以由纯 Python 函数完成；可选持久化不必成为首版前置条件 |
| [jianhao-travel-planner](https://github.com/awangwang123/jianhao-travel-planner) | 466★；路线书工作流 + `checklist.py` 机械检查 | 明确区分“机械检查通过”和“交通/票价/预约已被核实” |

以上数字与许可证状态仅作 2026-12-23 的快照，不是本项目的质量证明。许可证差异
（MIT/Apache-2.0、无 LICENSE、GPL-3.0 等）意味着只借鉴设计和接口，不复制代码和提示词。

### 6.2 由此形成的 lite 取舍

1. 保留一个 `create_agent` 工具循环，不恢复多 Agent、状态图业务编排或求解器。
2. 高德与 Tavily 都只做薄工具和只读查询；来源引用记录在会话内，不建爬虫或 RAG。
3. 高德接入使用只读白名单的官方 MCP 端点，但用同步的极薄 HTTP 客户端管理生命周期、
   工具超时、限流和来源编号；没有引入 beta 的 `MCPAdapter` 作为运行时依赖。
4. Tavily 只调用官方 Search/Extract HTTP 端点；不引入 SDK 中首版不需要的 Research/
   Crawl/Agent 能力。
5. 检查只做纯 Python 的 `submit_plan`：结构/来源、时间/交通、开放/预约、预算、用户
   约束、信息完整性。未确认预约、超时、未知费用等是警告；确定性的时间缺口、预算不足、
   酒店终点不符、来源不存在等才是错误。
6. 模型/工具/时间上限由运行配置控制。首版实测后曾把初值从 10/30/120 提高到
   25/70/100/240；2026-12-23 21:44 按用户要求取消回合级默认上限，让模型运行到
   给出最终回答。单次请求的网络超时仍保留；需要时可用 `LITE_MAX_*` 重新设置。
   该取舍与“不要过早截断”的用户偏好一致。

详细实现与真实联调记录见 [lite/ACCEPTANCE.md](../lite/ACCEPTANCE.md)。
