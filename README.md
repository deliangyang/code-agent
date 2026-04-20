# Coder Agent - AI 多 Agent 编程组手

一个基于 OpenAI API 的多 Agent 编程助手系统，支持任务拆分、代码生成、代码审查的完整工作流。

## 架构设计

```
┌─────────────┐     ┌──────────────┐     ┌──────────────┐
│  Planner    │────>│   Worker     │<───>│  Reviewer    │
│  Agent      │     │   Agent      │     │   Agent      │
│  (任务拆分)  │     │  (代码生成)   │     │  (代码审查)   │
└─────────────┘     └──────────────┘     └──────────────┘
        │                   │                     │
        ▼                   ▼                     ▼
┌─────────────┐     ┌──────────────┐     ┌──────────────┐
│   task/     │     │   result/    │     │  Review Loop │
│  (任务目录)  │     │  (结果目录)   │     │  (循环审查)   │
└─────────────┘     └──────────────┘     └──────────────┘
```

### 核心组件

- **Planner Agent**: 将复杂需求拆分为最小可执行任务（默认无工具模式，减少 token）
- **Worker Agent**: 使用 OpenAI API 进行代码生成，支持多轮对话和工具调用
- **Reviewer Agent**: 对代码进行审查，提出改进建议
- **Review Loop**: 自动执行 Coding → Review → Fix 循环，直到 Review 通过

### 工具集

| 工具 | 描述 |
|------|------|
| `read_file` | 读取文件内容 |
| `write_file` | 写入/创建文件 |
| `edit_file` | 替换文件中的指定文本 |
| `list_directory` | 列出目录内容 |
| `shell_exec` | 执行 Shell 命令 |
| `search_content` | 使用 ripgrep 搜索代码内容 |
| `find_file` | 查找匹配模式的文件 |

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置环境变量

```bash
cp .env.example .env
# 编辑 .env，填入你的 OpenAI API Key
```

### 3. 添加任务

```bash
# 方式1: AI 自动拆分需求为多个任务（默认无工具模式）
python scripts/add_task.py --requirement "帮我创建一个 Flask 的 REST API 服务..."

# 如需兼容旧流程，可显式启用工具模式
python main.py plan --use-tools "帮我创建一个 Flask 的 REST API 服务..."

# 方式2: 手动添加单个任务
python scripts/add_task.py --title "创建用户模型" --description "编写 User model 类..."
```

### 4. 启动 Worker 服务

```bash
python scripts/start_worker.py
```

Worker 会持续监听 task 目录，自动执行新任务。执行完成后，结果写入 result/ 目录。

### 5. 查看任务状态

```bash
python main.py status
```

## 项目结构

```
coder-agent/
├── config.py                  # 配置管理
├── main.py                    # 主入口
├── requirements.txt           # 依赖
├── .env.example               # 环境变量示例
├── scripts/
│   ├── add_task.py            # 添加任务脚本
│   └── start_worker.py        # 启动 Worker 脚本
├── src/
│   ├── core/
│   │   ├── agent.py           # Agent 基类
│   │   ├── conversation.py    # 多轮对话引擎
│   │   └── tools.py           # 工具调用实现
│   ├── agents/
│   │   ├── planner.py         # Planner Agent
│   │   ├── worker.py          # Worker Agent
│   │   └── reviewer.py        # Reviewer Agent
│   ├── models/
│   │   ├── task.py            # Task 数据模型
│   │   └── state.py           # 状态管理器
│   ├── services/
│   │   ├── planner_service.py # Planner 服务
│   │   ├── task_worker.py     # Task Worker 服务
│   │   └── review_loop.py     # Review 循环逻辑
│   └── prompts/
│       └── agent_prompts.py   # 系统提示词
├── task/                      # 任务目录
└── result/                    # 结果目录
```

## 目录结构

每个项目的任务存储在用户目录下：

```
~/.coder-agent/{项目绝对路径(-分隔)}/
├── task/              # 任务目录
│   ├── task-001/      # 每个任务独立子目录
│   │   ├── description.md
│   │   ├── state.json
│   │   └── log.md
│   └── task-002/
└── result/            # 任务结果目录
```

可通过环境变量 `TASK_DIR` 和 `RESULT_DIR` 覆盖默认路径。

## Review 流程

```
1. Worker 编写代码 → status: CODING_DONE
2. Reviewer 审查代码 → status: REVIEWING
3. 如果不通过:
   a. 记录 Review 建议
   b. Worker 根据建议修改代码
   c. 回到步骤 2
4. 如果通过:
   a. status: COMPLETED
   b. 写入 result/ 目录
   c. 进入下一个任务
```

## 断点续跑

任务执行过程中会自动保存状态到 state.json。如果执行中断，重启 Worker 服务后会自动从上次进度继续执行。

## 系统提示词

所有 Agent 的系统提示词定义在 `src/prompts/agent_prompts.py` 中，支持自定义修改以适应不同项目的编码风格和规范。
