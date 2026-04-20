# Coder-Agent 项目设计文档

## 目标

构建 AI 多 Agent 编程助手（coder-agent），使用 OpenAI 兼容 API 实现任务拆分、代码生成、代码审查的自动化工作流。

## 架构概览

```
用户需求 → Planner(拆分任务) → Worker(代码生成) ⇄ Reviewer(代码审查) → 完成
                                       ↑____ Review Loop ____↓
```

三个 Agent 共享一个 ConversationEngine 上下文（一个 task 一个 engine），通过 OpenAI API 流式交互 + tool call 完成工作。

## 运行时目录结构

**核心约束：禁止污染项目目录**

```
~/.coder-agent/{项目绝对路径(/替换为-)}/
├── task/                          # 任务目录
│   ├── task-001/
│   │   ├── description.md         # 任务描述
│   │   ├── state.json             # 任务状态持久化
│   │   └── log.md                 # 执行日志
│   ├── task-002/...
├── result/                        # 任务结果
│   ├── task-001.result.md
│   └── task-002.result.md
└── coder-agent.log                # 运行日志（终端不输出日志）
```

项目目录只放源码和配置，不存放运行时文件。

## CLI 入口

```
python main.py plan <requirement>        # AI 拆分需求为多个任务
python main.py add -t <title> -d <desc>  # 手动添加单个任务
python main.py run [task_id]             # 启动 Worker（指定 task 或轮询所有 pending）
python main.py status                    # 查看待处理任务
python main.py tokens                    # 查看 token 消耗统计
```

## 配置

`config.py` — dataclass + `.env` 自动加载（python-dotenv）

| 环境变量 | 默认值 | 说明 |
|---------|--------|------|
| OPENAI_API_KEYX | (必填) | API Key |
| OPENAI_BASE_URL | "" | 自定义 API 地址 |
| MODEL_NAME | gpt-4o | 模型名称 |
| MAX_TOKENS | 4096 | 单次最大 token |
| TEMPERATURE | 0.1 | 生成温度 |
| REQUEST_TIMEOUT | 300.0 | API 超时秒数 |
| POLL_INTERVAL | 5.0 | Worker 轮询间隔 |
| MAX_REVIEW_ROUNDS | 10 | 最大审查轮数 |
| MAX_CONVERSATION_TURNS | 50 | 单轮最大 tool call 循环 |

`Config.get_client_kwargs()` 返回 `api_key` + `base_url`(如有) + `timeout`。

`Config.task_dir` / `Config.result_dir` 是 property，通过 `_resolve_dir()` 计算：`~/.coder-agent/{cwd路径(/替换为-)}/{task|result}`。

## 数据模型

**TaskStatus** 枚举：`pending → in_progress → coding_done → reviewing → review_passed/review_failed → completed/failed/paused`

**TaskState** dataclass：
- `task_id, title, description` — 基本信息
- `status, current_phase` — 当前状态
- `conversation_history` — 完整对话历史（跨 worker/reviewer 共享）
- `review_history` — 审查历史列表
- `current_review_round` — 当前审查轮次
- `files_modified` — 修改的文件列表
- `logs` — 日志条目

**TaskManager** — 单例（`__new__` 实现），负责 task 的 CRUD 和持久化：
- `task_dir` / `result_dir` 从 Config 初始化
- `save_state / load_state` — JSON 序列化到 `state.json`
- `save_result / append_log / load_description`
- `list_pending_tasks()` — 返回 status 为 pending/paused/failed 的任务

## 核心模块

### ConversationEngine (`src/core/conversation.py`)

多轮对话引擎，一个 task 共用一个实例：

- **流式输出**：`stream=True`，`stream_options={"include_usage": True}`
- **Tool call 处理**：流式拼接 delta.tool_calls（id/name/arguments），完成后批量执行
- **上下文压缩**：发送 API 请求前调用 `_compress_history()`
  - 最近 4 条 tool_result 保持完整
  - 更早的 tool_result 超过阈值（首尾各 120 字符 + 240 + 100 字符）自动截断为 `head...[N chars truncated]...tail`
  - 不修改原始 `self.messages`，只压缩发送副本
- **生命周期**：`StreamLogger` 共享同一个 Live 实例
  - `open_session()` → 清屏 + 启动 Live
  - `start_turn()` / `finish_turn()` — 每次 API 调用的状态切换
  - `close_session()` → 任务结束时关闭 Live

### ToolRegistry (`src/core/tools.py`)

9 个工具，`work_dir` 决定工具操作的基础目录：

| 工具名 | 参数 | 说明 |
|--------|------|------|
| read_file | file_path, offset?, limit? | 读取文件，支持按行范围读取 |
| write_file | file_path, content | 写入文件 |
| edit_file | file_path, old_str, new_str | 替换唯一字符串 |
| list_directory | dir_path? | 列出目录内容 |
| shell_exec | command, timeout? | 执行 shell 命令 |
| search_content | pattern, file_type?, max_results? | rg 搜索（2行上下文） |
| search_context | pattern, file_path?, file_type?, context?, max_results? | rg 搜索（默认20行上下文） |
| find_file | pattern | rg --files 查找文件 |
| syntax_check | file_path | 语法检查 |

**关键区分**：
- Planner 的 ToolRegistry `work_dir` = `~/.coder-agent/{项目}/`（写入 task 目录）
- Worker/Reviewer 的 ToolRegistry `work_dir` = `os.getcwd()`（操作项目源码）

### StreamLogger (`src/core/stream_logger.py`)

Rich Live + Panel 终端流式输出：
- **单个 Live 实例**：open_session 创建，close_session 销毁，中间 start_turn/finish_turn 不重建
- 固定可视区域（22 行），滚动日志
- border 颜色区分角色：worker=blue, reviewer=green, planner=yellow
- 状态栏显示：thinking / executing(工具名) / done

### SyntaxChecker (`src/core/syntax_checker.py`)

6 种语言语法检查：Python(ast+py_compile)、JS(node --check)、TS(tsc/deno/ts-node)、Go(gofmt+go vet)、PHP(php -l)、Shell(bash -n)

### TokenTracker (`src/core/token_tracker.py`)

单例，按 task 记录 token 消耗，支持成本估算（内置主流模型价格表）。

## Agent 模块

### PlannerAgent (`src/agents/planner.py`)

- 系统 prompt：`PLANNER_PROMPT`
- `ToolRegistry(work_dir=task_dir.parent)` — 工具操作 `~/.coder-agent/{项目}/`
- AI 在 `task/` 目录下创建 `task-NNN/description.md` + `task-NNN/state.json`
- `_next_task_number()` 扫描 task 目录已有最大编号 +1

### WorkerAgent (`src/agents/worker.py`)

- 系统 prompt：`WORKER_PROMPT`
- `ToolRegistry(work_dir=os.getcwd())` — 工具操作项目源码目录
- `run_with_engine(task_id, engine, state)` — 共享 engine 的入口
- user_prompt 直接注入任务描述，告知"任务信息已提供，不要查找 task 目录"
- 编码完成后自动 `syntax_check_and_fix`（失败则再让 AI 修一轮）
- `_get_modified_files()` 从对话历史提取 write_file/edit_file 操作的文件路径，过滤依赖目录

### ReviewerAgent (`src/agents/reviewer.py`)

- 系统 prompt：`REVIEWER_PROMPT`
- 从 state.files_modified 读取文件内容，注入到 review prompt
- `chat_completion()` 单轮调用（不循环 tool call）
- `_parse_feedback()` 解析 JSON（支持 code block 包裹和裸 JSON）

## 服务层

### PlannerService (`src/services/planner_service.py`)

- `plan(requirement)` → 调用 PlannerAgent.run() → 为每个 task 补全 state.json
- `add_single_task(title, description)` → 手动创建 task，自增编号

### ReviewLoop (`src/services/review_loop.py`)

核心执行流程：

```
1. 加载 state，处理 FAILED 重试（有代码→从 review 继续，无代码→重新开始）
2. 构建 engine（恢复 conversation_history）
3. Worker 编码 → syntax_check → 保存 state
4. 无代码改动 → 直接完成
5. Review 循环（最多 max_review_rounds 轮）：
   a. Reviewer 审查 → 通过 → 完成
   b. 不通过 → Worker 修改 → syntax_check → 继续
6. finally: engine.close() 关闭 StreamLogger Live
```

### TaskWorkerService (`src/services/task_worker.py`)

- `start()` — 轮询 task 目录，处理 pending 任务
- `execute_once(task_id)` — 执行单个任务
- 异常处理：catch 后标记 FAILED

## Agent 提示词设计

### WORKER_PROMPT 要点

- **禁止访问 task 目录**：任务信息已在对话中提供
- **减少 token**：不重复读文件、优先 edit_file、按需读取（offset/limit）、用搜索代替全读
- **工具优先级**：edit_file > search_context > read_file > write_file
- **禁止废话**：直接执行，不确认不重复

### REVIEWER_PROMPT 要点

- **只输出 JSON**：`{"approved":bool,"comments":"...","suggestions":[...]}`
- 只审查传入的文件，跳过依赖目录
- 只关注功能性和正确性

### PLANNER_PROMPT 要点

- 在 `task/` 目录下创建子目录和文件
- 文件路径：`task/task-NNN/description.md`
- **最小原子性**：单一职责、独立可验证、无内部依赖、明确输入输出、原子操作
- **依赖检查**：前置/后置依赖标注、循环依赖检测、隐式依赖识别、DAG 执行顺序
- **异常处理**：失败场景识别、回滚策略、重试机制、降级方案
- **description.md 结构**：背景目标、前置条件（依赖）、技术实现、文件清单、验收标准、异常处理、依赖任务

## 已解决的踩坑

1. **Python 3.10 兼容**：需要 `from __future__ import annotations`
2. **Rich markup**：关闭标签用 `[/]`，Panel 内容必须 `Text.from_markup()`
3. **Console 颜色**：需要 `Console(force_terminal=True)`
4. **TaskManager 单例**：`__new__` 实现，`_initialized` 防止重复初始化
5. **Config property**：task_dir/result_dir 是 property，不能直接赋值
6. **Live 滚动问题**：每个 API 调用不能 start/stop Live，改为 session 级生命周期
7. **Planner 路径**：work_dir 必须指向系统目录（`~/.coder-agent/{项目}/`），不是项目目录
8. **AI 误读 task 目录**：提示词必须明确告知"任务信息已提供，禁止查找 task 目录"
9. **Token 浪费**：对话历史自动压缩 + 提示词约束减少重复读取

## 文件清单

```
coder-agent/
├── .env                           # 环境变量
├── config.py                      # 配置管理（61行）
├── main.py                        # CLI 入口（78行）
├── plan.md                        # 本文档
├── requirements.txt               # openai, python-dotenv, rich
├── src/
│   ├── core/
│   │   ├── agent.py               # Agent 基类（20行）
│   │   ├── conversation.py        # 对话引擎+上下文压缩（222行）
│   │   ├── tools.py               # 9个工具定义+执行（351行）
│   │   ├── syntax_checker.py      # 6种语言语法检查（407行）
│   │   ├── token_tracker.py       # Token统计单例（115行）
│   │   └── stream_logger.py       # Rich终端流式输出（131行）
│   ├── agents/
│   │   ├── planner.py             # Planner Agent（77行）
│   │   ├── worker.py              # Worker Agent（155行）
│   │   └── reviewer.py            # Reviewer Agent（147行）
│   ├── models/
│   │   ├── task.py                # TaskState/TaskStatus（56行）
│   │   └── state.py               # TaskManager单例（141行）
│   ├── services/
│   │   ├── planner_service.py     # 任务创建服务（94行）
│   │   ├── task_worker.py         # Worker轮询服务（70行）
│   │   └── review_loop.py         # Review循环（205行）
│   └── prompts/
│       └── agent_prompts.py       # 三个Agent提示词（124行）
└── scripts/
    ├── add_task.py                # 添加任务脚本（68行）
    └── start_worker.py            # 启动Worker脚本（61行）
```
