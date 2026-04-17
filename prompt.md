# Coder-Agent 系统提示词

## 项目概述

构建一个 AI 多 Agent 编程助手系统（coder-agent），使用 OpenAI API 实现任务拆分、代码生成、审查自动化的工作流。

## 核心架构

**三个 Agent + 共享对话上下文 + 工具调用 + Review 循环**

```
用户需求 -> Planner(拆分任务) -> Worker(编写代码) <-> Reviewer(代码审查) -> 完成
                                       ^_____ Review Loop _____|
```

- **Planner Agent**: 将需求拆分为最小可执行任务,在系统目录创建 task 子目录和描述文件
- **Worker Agent**: 读取任务描述,使用工具(读/写/编辑文件、shell、搜索)完成代码编写
- **Reviewer Agent**: 审查代码,只输出 JSON 格式结果
- **Review Loop**: Worker 编码 -> Reviewer 审查 -> 不通过则 Worker 修改 -> 循环直到通过.一个 task 共用一个 ConversationEngine 实例,对话历史跨 Worker/Reviewer 共享

## 关键约束与规则

### 1. 运行时目录隔离(绝对禁止污染项目目录)
- task/result 等所有运行时文件存储在 `~/.coder-agent/{项目绝对路径(/替换为-)}/`
- 项目目录只放源码和配置文件
- Planner Agent 的文件操作 `work_dir` 指向 `~/.coder-agent/{项目}/`
- Worker/Reviewer 的文件操作 `work_dir` 指向当前项目目录
- `FileSystemTool` 必须支持 `work_dir` 参数,所有路径通过 `_resolve(file_path)` 拼接

### 2. 禁止 AI 访问 task 目录
- AI 通过 tool call 查找 `task-NNN` 目录时必须被禁止
- 任务描述已通过系统消息注入对话上下文
- 工具只能操作项目源码,不能读写 task 目录

### 3. Token 消耗优化
- **read_file 支持 offset/limit 参数**,只读需要的部分行
- **对话历史自动压缩**:发送 API 前,旧 tool_result 自动截断(首尾保留),最近 4 条保持完整
- **提示词约束**:禁止重复读取、优先 edit_file、用搜索代替全读
- 单例 TokenTracker,按任务记录,支持成本估算

### 4. 终端输出要求
- 日志仅输出到文件(`~/.coder-agent/{项目}/coder-agent.log`),终端不显示日志
- Rich Live + Panel 实现固定可视区域流式输出
- 始终复用同一个 Live 实例,`open_session()` 创建一次,`close_session()` 销毁,中间不重建

### 5. 路径解析(FileSystemTool 必须支持 work_dir)
- `FileSystemTool.__init__(work_dir)` + `_resolve(file_path)` 拼接路径
- 相对路径拼接到 work_dir,绝对路径不变
- Planner 的 `write_file("task/task-001/description.md")` 应写入 `~/.coder-agent/{项目}/task/task-NNN/`
- Worker 的 `read_file("src/main.py")` 应读取 `{项目目录}/src/main.py`

### 6. API 消息顺序
- 必须先追加 `assistant(tool_calls=...)`,再追加 `tool(tool_call_id=..., content=...)`
- 反向会导致 OpenAI API 拒绝(role "tool" must be response to preceeding message with "tool_calls")

### 7. Task ID 自增
- 基于 task 目录中已有最大 task-NNN 编号 + 1
- 不会覆盖已有任务

### 8. 空 state.json 处理
- Planner AI 可能创建空 `{}` state.json
- `_init_task_state` 必须检查文件内容是否包含有效 `task_id` 字段,而非仅检查文件是否存在

## 数据模型

### TaskStatus 枚举
`pending -> in_progress -> coding_done -> reviewing -> review_passed/review_failed -> completed/failed/paused`

### TaskState
- 基本信息:`task_id, title, description`
- 状态:`status, current_phase, error`
- 对话:`conversation_history`(完整共享历史)
- 审查:`review_history, current_review_round`
- 文件:`files_modified`(write_file/edit_file 操作的文件,过滤依赖目录)
- 时间戳:`started_at, completed_at, last_updated`
- 日志:`logs`

### TaskManager
- 单例模式(`__new__` + `_initialized` 防重复初始化)
- 从 Config 获取 `task_dir / result_dir`
- `save_state/load_state`(JSON 序列化)
- `list_pending_tasks()` 返回 pending/paused/failed
- `append_log/save_result/load_description`

## 技术栈与配置

### 环境
- Python 3.10+,需要 `from __future__ import annotations`
- openai >= 1.0.0, python-dotenv >= 1.0.0, rich >= 13.0.0

### 配置(Config dataclass + .env 自动加载)
| 环境变量 | 默认 | 说明 |
|---------|------|------|
| OPENAI_API_KEYX | 必填 | |
| OPENAI_BASE_URL | "" | 自定义 API 地址 |
| MODEL_NAME | gpt-4o | |
| MAX_TOKENS | 4096 | |
| TEMPERATURE | 0.1 | |
| REQUEST_TIMEOUT | 300 | 秒 |
| POLL_INTERVAL | 5 | Worker 轮询间隔 |
| MAX_REVIEW_ROUNDS | 10 | |
| MAX_CONVERSATION_TURNS | 50 | 单轮最大 tool call 循环 |

## CLI 入口

```
python main.py plan <requirement>          AI 拆分需求为任务
python main.py add -t <title> -d <desc>    手动添加单个任务
python main.py run [task_id]               执行任务(指定或轮询)
python main.py status                      查看待处理任务
python main.py tokens                      Token 统计
```

## 工具列表(9 个,注册在 ToolRegistry 中)

| 工具 | 参数 | 说明 |
|------|------|------|
| read_file | file_path, offset?, limit? | 支持按行范围读取 |
| write_file | file_path, content | |
| edit_file | file_path, old_str, new_str | 替换唯一字符串 |
| list_directory | dir_path? | |
| shell_exec | command, timeout? | |
| search_content | pattern, file_type?, max_results? | rg 2行上下文 |
| search_context | pattern, file_path?, file_type?, context?, max_results? | rg 默认20行上下文 |
| find_file | pattern | rg --files |
| syntax_check | file_path | 6种语言检查 |

## 核心模块

### ConversationEngine
- 流式 stream=True + include_usage
- tool call 流式拼接 delta(id/name/arguments)
- 发送前 `_compress_history()` 自动截断旧 tool_result
- 生命周期:`open_session()` -> 多次 `start_turn()`/`finish_turn()` -> `close_session()`
- `set_history()` 恢复对话历史(跨 Worker -> Reviewer 共享)
- 消息顺序:先 append assistant(tool_calls),再执行 tool call 并 append tool result

### ToolRegistry + FileSystemTool
- `FileSystemTool(work_dir=...)` 初始化时传入工作目录
- `_resolve(file_path)` 相对路径拼接到 work_dir,绝对路径不变
- `read_file/write_file/edit_file/list_directory` 全部通过 `_resolve()` 解析路径

### StreamLogger
- Rich Live + Panel
- `open_session()`: 清屏 `\x1b[2J\x1b[H` + 启动 Live
- `start_turn()`: 重置 thinking 状态
- `finish_turn()`: 记录完成状态
- `close_session()`: 停止 Live
- border 颜色:worker=blue, reviewer=green, planner=yellow
- 固定 22 行可视区域,超出滚动

### SyntaxChecker
- Python (ast + py_compile), JS (node --check), TS (tsc/deno), Go (gofmt), PHP (php -l), Shell (bash -n)

### WorkerAgent
- `run_with_engine(task_id, engine, state)` 共享 engine
- AI 收到任务后直接执行,user_prompt 注入完整描述
- 编码完成后自动 `syntax_check_and_fix`(失败再让 AI 修一轮)
- `_get_modified_files()` 从对话历史提取修改的文件,过滤 node_modules/vendor 等

### ReviewerAgent
- 从 `state.files_modified` 读取文件内容注入 prompt
- 单轮 `chat_completion()`(不循环 tool call)
- `_parse_feedback()` 解析 JSON(支持 code block 和裸 JSON)

## Review Loop 执行流程

```
1. 加载 state,处理 FAILED 重试:
   - 有代码 -> status=coding_done(从 review 继续)
   - 无代码 -> status=pending(完整重新开始)
2. 构建 engine,恢复 conversation_history
3. Worker 编码 -> syntax_check -> 保存 state/modified_files
4. 无代码改动 -> 直接完成
5. Review 循环(max_rounds 轮):
   a. Reviewer 审查 -> 通过 -> 状态=completed,保存 result.md
   b. 不通过 -> Worker 修改 -> syntax_check -> 再次 Review
   c. 超轮数 -> status=failed
6. try/finally: engine.close()
```

## Agent 提示词

### WORKER_PROMPT(关键点)
- 禁止访问 task 目录(任务信息已在对话中提供)
- 不重复读文件(已读内容在上下文中可见)
- 优先 edit_file(而非 read + write 全量重写)
- read_file 用 offset/limit 按需读取
- 用 search_context 搜索关键词定位代码
- 工具优先级:edit_file > search_context > read_file > write_file
- 禁止回复确认或重复需求,直接执行

### REVIEWER_PROMPT
- 只输出 JSON:`{"approved":bool,"comments":"...","suggestions":[...]}`
- 只审查传入文件,跳过依赖目录
- 只关注功能性和正确性,不纠结风格

### PLANNER_PROMPT
- 在 `task/` 目录下创建 `task-NNN/description.md` 和 `task-NNN/state.json`
- 文件路径示例:`task/task-001/description.md`

## 目录结构

```
coder-agent/
├── .env
├── config.py                         # 配置管理
├── main.py                           # CLI 入口
├── requirements.txt
├── src/
│   ├── core/
│   │   ├── agent.py                  # Agent 基类
│   │   ├── conversation.py           # 对话引擎 + 历史压缩
│   │   ├── tools.py                  # 9 个工具 + ToolRegistry
│   │   ├── syntax_checker.py         # 6 语言语法检查
│   │   ├── token_tracker.py          # Token 统计
│   │   └── stream_logger.py          # Rich 终端输出
│   ├── agents/
│   │   ├── planner.py                # Planner
│   │   ├── worker.py                 # Worker
│   │   └── reviewer.py              # Reviewer
│   ├── models/
│   │   ├── task.py                   # TaskState/TaskStatus
│   │   └── state.py                  # TaskManager
│   ├── services/
│   │   ├── planner_service.py        # 任务创建
│   │   ├── task_worker.py            # Worker 轮询
│   │   └── review_loop.py            # Review 循环
│   └── prompts/
│       └── agent_prompts.py          # 提示词
└── scripts/
    ├── add_task.py
    └── start_worker.py

运行时:~/.coder-agent/{项目路径名}/task/ result/ coder-agent.log
```
