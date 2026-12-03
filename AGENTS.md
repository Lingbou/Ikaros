# AGENTS.md — Ikaros 开发与协作规范

本文件是 Ikaros 仓库中所有人类与 AI Agent 的强制性工作规范。它约束需求判断、代码修改、验证、提交和清理；如果本文件与 README、历史实现或其他文档冲突，以本文件为准。

## 零、项目定位

1. **Ikaros 是当前唯一目标。**
   当前工作树是 Ikaros 的重写基线，不是 Freehand 的产品分支，也不是旧 Ikaros 的回滚目标。不要因为历史 checkpoint 里存在旧代码，就擅自恢复旧目录、旧协议或旧实现。

2. **harness 能力优先。**
   当前阶段优先推进 Agent harness 的大框架和核心能力，不以维护 Freehand 的 Web、TUI、Electron 产品体验为目标。UI 和产品层可以后续重写或替换。

3. **向 Codex 风格迁移。**
   Agent 控制、线程与会话管理、上下文预算、工具执行、调度、预算和恢复语义应向 Codex harness 对齐。`.temp/codex/` 是设计参考，`.temp/freehand/` 是当前代码来源参考；两者都不是运行时依赖。

4. **破坏性重构优先。**
   项目仍处于 Pre-1.0 Alpha。内部接口、协议、数据库 schema 和目录结构可以为了更好的设计直接改；不要为了兼容旧实现增加 shim、迁移层或废弃路径。

5. **显式重置，不做静默兼容。**
   协议或 schema 变更时同步提升版本、更新生成物和测试。开发数据按项目约定显式重建；不得静默删除、改写或迁移用户数据。

6. **当前权限模式为 Full Access。**
   现阶段不把审批流或权限系统作为 harness 迭代重点；除非用户明确要求，不要擅自增加 approval prompt、沙箱策略或权限决策层。命令仍然只能在当前工作区和用户明确授权的范围内操作。

## 一、当前仓库结构

- `src/freehand/runtime/`：当前 Agent 内核。标准库优先，必须保持 Python 3.9 可导入，直到架构变更明确取消该约束。
- `src/freehand/runtime/agent.py`：当前 ReAct 循环、工具执行、会话目录、重试和取消逻辑。
- `src/freehand/runtime/providers.py`：OpenAI Responses、OpenAI Chat、Anthropic 的 Provider 与流式传输层，是后续迁移的重要参考。
- `src/freehand/runtime/` 其余模块：认证、压缩、调用追踪、进度、Shell 环境和 WebSocket 客户端。
- `src/freehand/` 顶层模块：CLI、会话、TUI、Web、Workbench、会话快照和产品集成。
- `src/freehand/web/`：浏览器前端；`desktop/`：Electron 外壳，不包含 Agent 核心逻辑。
- `tests/`：离线测试和模型/运行环境 fake。
- `.temp/`：参考仓库和实验材料，已忽略，不作为产品代码或提交内容。
- `docs/`、`scripts/`：文档和生成脚本；目录名后续可以随 Ikaros 重命名调整。

目录重构后，必须同步更新本节；不要让本文件长期指向不存在的路径。

## 二、架构与代码底线

1. **Agent 核心必须可测试。**
   模型调用、工具执行、上下文构建、预算、调度和恢复逻辑必须能通过 fake provider、临时目录和离线测试验证。禁止在离线测试中调用真实模型 API。

2. **模型可见行为是架构变更。**
   `prompt.md`、工具 schema、状态行、harness notes、首条消息上下文等属于模型可见行为。相关修改必须在同一个变更中说明原因、影响和测试，不允许作为无关重构偷偷改变。

3. **上下文管理必须显式。**
   上下文选择、预算、压缩、保留工具结果和恢复策略应由 harness 明确控制并记录事件；不要回退到“模型自己编辑 transcript 就够了”的单一策略。

4. **工具边界必须明确。**
   新增或修改工具时，必须定义参数校验、超时、输出上限、错误语义和并发/写入约束。工具执行结果要能被持久化和重放。

5. **Provider 层与 Agent 层解耦。**
   Provider 负责请求、流式解析、重试和消息格式转换；Agent 负责回合、工具调用、上下文和生命周期。不要把产品 UI 逻辑写进 Provider。

6. **状态持久化优先可恢复。**
   会话、运行、工具结果和关键事件必须能恢复或诊断。任何状态机、事件格式或数据库变更都要有明确的失败、取消、重启和显式重置语义。

7. **不要引入无理由依赖。**
   新增依赖必须有明确收益，并说明 Windows + Linux 行为。`src/freehand/runtime/` 继续保持最小依赖和可嵌入性，除非架构变更明确取消该限制。

8. **安全边界。**
   凭据、token、API key 和 `auth.json` 内容不得进入日志、测试 fixture、trace、transcript、Issue、PR 或命令输出。运行数据的清理只能针对当前任务明确指定的目录。

## 三、开发流程

1. 先阅读本文件和当前代码，确认改动属于 harness、产品层还是基础设施。
2. 对重要功能或重构，先明确目标、边界、失败语义和验证方式，再修改代码。
3. 一个变更只做一个主题；不要顺手格式化无关文件，不要把旧代码恢复和新重构混在一起。
4. 如使用隔离开发，worktree 放在 `.temp/worktrees/`；完成后清理 worktree 和临时分支。
5. 提交信息使用 Conventional Commits，例如 `feat(runtime): ...`、`refactor(agent)!: ...`。
6. 除非用户明确要求，不 commit、不 push、不 tag、不创建 PR。用户要求提交时，使用 `git commit -s -S`；只提交本次任务自己的改动。
7. 不修改、覆盖或删除与任务无关的用户改动。

## 四、常用命令

```bash
uv sync --extra dev
uv run pyflakes src tests
uv run pytest -q
uv run pytest -q tests/test_runtime.py -k <name>
```

全量测试可能包含当前平台不支持的终端或桌面测试；应优先运行与本次改动相关的测试，并在结果中明确说明未覆盖的部分。

## 五、代码风格

- Python 代码保持现有格式和可移植性要求；`src/freehand/runtime/` 不得无意引入 Python 3.10+ 语法。
- 行宽不超过 120 字符。
- 注释解释“为什么”，不要复述“做了什么”。
- 行为变更必须同时增加或更新测试。
- 用户可见变更应同步更新 `CHANGELOG.md`。
- 版本号或协议/schema 变更时，同步更新所有生成物、测试和文档。

## 六、完成标准

一个任务完成前应确认：

- 代码、测试和必要文档属于同一交付范围；
- 相关定向测试通过，或明确记录未通过原因；
- 没有提交生成目录、`__pycache__`、`.egg-info`、临时文件或密钥；
- `.temp/` 只保留参考资料，不混入产品代码；
- 没有自动 commit、push 或 tag。
