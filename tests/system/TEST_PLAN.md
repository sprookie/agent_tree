# Agent-Tree 系统测试规格说明书（CMMI 体系）

**项目**: agent-tree — 多层树形子代理系统
**版本**: 0.1.0
**日期**: 2026-07-29
**依据**: docs/superpowers/specs/2025-06-05-agent-tree-design.md
　　　　 docs/superpowers/specs/2026-07-01-tui-observability-design.md
**测试类型**: 系统测试（端到端，灰盒）

---

## 1. 测试范围与策略

### 1.1 测试对象
| 模块 | 源文件 | 功能域 |
|------|--------|--------|
| 任务解析 | tree_parser.py | @tree 语法解析 |
| 树结构 | tree_node.py | TreeNode 数据模型 |
| Agent 构建 | tree_agent.py | 递归 deepagents 图组装 |
| 执行引擎 | tree_executor.py | 自底向上执行 + 事件流 |
| 事件系统 | events.py | 6 种 StreamEvent |
| 事件路由 | tui/router.py | per-node 缓冲 + 焦点 |
| 树视图 | tui/widgets/tree_view.py | 树形进度渲染 |
| 焦点流 | tui/widgets/focus_stream.py | 节点实时流渲染 |
| 任务输入 | tui/widgets/task_input.py | @tree 输入 |
| 适配器 | tui/adapter.py | 事件→组件桥接 |
| 应用 | tui/app.py | 布局/快捷键/编排 |
| CLI | cli.py | 命令行入口 |

### 1.2 测试方法
- **TUI 驱动场景**：通过 `TreeApp.run_test()` 无头运行，驱动真实执行管线，截图 SVG 验证渲染。
- **逻辑驱动场景**：直接调用 `TreeExecutor` / `EventRouter` 等组件，验证端到端行为，无需 TUI。
- **CLI 驱动场景**：调用 `cli.main()` 模拟命令行，验证参数解析与分发。
- 所有场景使用 `ScriptedAgent` 模拟 LLM，无真实 API 调用，确定性可复现。

### 1.3 严重度分级
- **P0**：阻断核心流程（执行失败、崩溃、数据丢失）
- **P1**：功能错误但可绕过
- **P2**：显示/边界瑕疵

---

## 2. 测试用例清单（按功能域）

### ST-PARSE 任务输入与解析（tree_parser）

| 用例 ID | 功能点 | 前置条件 | 测试步骤 | 预期结果 | 优先级 |
|---------|--------|----------|----------|----------|--------|
| ST-PARSE-01 | @tree 标准格式 | 输入含 @tree + 缩进 | 解析 `@tree\nroot\n  - a\n  - b` | root 有 2 个子节点 | P0 |
| ST-PARSE-02 | 无标记纯文本 | 无 @tree | 解析 `plain task` | 单节点 description=全文 | P1 |
| ST-PARSE-03 | tab 缩进 | 使用 \t | 解析 tab 缩进树 | 正确识别层级 | P1 |
| ST-PARSE-04 | 混合 - 和 * 标记 | 混用 | 解析 `- a` 和 `* b` | 两个子节点均识别 | P2 |
| ST-PARSE-05 | 注释与空行 | 含 # 注释 | 解析带注释文本 | 注释被忽略 | P2 |
| ST-PARSE-06 | 空 @tree | 仅标记 | 解析 `@tree\n` | "(empty tree)" | P1 |
| ST-PARSE-07 | 三层嵌套 | 深缩进 | 解析 3 层树 | node_path=(0,0,0) depth=3 | P1 |
| ST-PARSE-08 | 4 空格缩进 | 标准 | 解析 4 空格缩进 | 层级正确 | P2 |
| ST-PARSE-09 | CRLF 换行 | Windows | 解析 \r\n 结尾文本 | 正确拆行 | P2 |
| ST-PARSE-10 | parse_file | 文件 | 解析文件 | 内容与直接解析一致 | P1 |

### ST-EXEC 执行引擎（tree_executor）

| 用例 ID | 功能点 | 前置条件 | 测试步骤 | 预期结果 | 优先级 |
|---------|--------|----------|----------|----------|--------|
| ST-EXEC-01 | 全部成功执行 | 2 叶树 | 执行 | 每节点 running→done | P0 |
| ST-EXEC-02 | 单叶直接执行 | 无子节点 | 执行 | _run_leaf 被调用 | P0 |
| ST-EXEC-03 | 部分失败容错 | 1 成功 1 失败 | 执行 | 树不中断，摘要含失败占位 | P0 |
| ST-EXEC-04 | 全部失败 | 所有子节点失败 | 执行 | 根抛 RuntimeError | P0 |
| ST-EXEC-05 | 并行兄弟 | 5 兄弟 | 执行 | 全部 done | P1 |
| ST-EXEC-06 | 自底向上顺序 | 3 层树 | 执行 | 叶先完成，父后摘要 | P1 |
| ST-EXEC-07 | 逐层摘要 | 多层 | 执行 | 每层有摘要输出 | P1 |
| ST-EXEC-08 | 错误事件发射 | 失败叶 | 执行 | error 事件含错误信息 | P0 |
| ST-EXEC-09 | elapsed 计时 | 任意 | 执行 | done 事件含 elapsed | P2 |

### ST-EVT 事件系统（events + dispatch）

| 用例 ID | 功能点 | 前置条件 | 测试步骤 | 预期结果 | 优先级 |
|---------|--------|----------|----------|----------|--------|
| ST-EVT-01 | NodeStatus running/done | 执行 | 捕获事件 | 各节点有 running+done | P0 |
| ST-EVT-02 | NodeStatus error | 失败 | 捕获 | error 事件含 error 字段 | P0 |
| ST-EVT-03 | Token 流式 | agent 流式输出 | 捕获 | TokenEvent 含文本 | P0 |
| ST-EVT-04 | ToolCall | agent 调工具 | 捕获 | ToolCallEvent 含名称/参数 | P0 |
| ST-EVT-05 | ToolResult 成功 | 工具返回 | 捕获 | is_error=False | P0 |
| ST-EVT-06 | ToolResult 错误 | 工具失败 | 捕获 | is_error=True | P0 |
| ST-EVT-07 | Thinking | reasoning_content | 捕获 | ThinkingEvent 含文本 | P1 |
| ST-EVT-08 | Delegation child_path | 多次 task 调用 | 捕获 | child_path 递增 (0,0)(0,1) | P0 |
| ST-EVT-09 | 中间层归属 | 3 层树 | 捕获 | mid 摘要 token 归属 (0,) | P0 |
| ST-EVT-10 | node_path 全携带 | 任意 | 检查 | 所有事件含 node_path | P0 |

### ST-ROUTER 事件路由（router）

| 用例 ID | 功能点 | 前置条件 | 测试步骤 | 预期结果 | 优先级 |
|---------|--------|----------|----------|----------|--------|
| ST-ROUTER-01 | per-node 缓冲 | 发布多节点事件 | 查询 | 各节点独立缓冲 | P0 |
| ST-ROUTER-02 | 自动跟随 | 发布 running | 查焦点 | 跟随最新 running | P0 |
| ST-ROUTER-03 | 手动切换焦点 | set_focus | 查焦点 | 固定到指定节点 | P0 |
| ST-ROUTER-04 | 自动跟随关闭 | 手动后发布 running | 查焦点 | 不跟随 | P0 |
| ST-ROUTER-05 | 历史回放 | 切换焦点 | 获取历史 | 返回该节点全部事件 | P1 |
| ST-ROUTER-06 | 容量溢出 | capacity=3 发 5 条 | 查询 | 保留最新 3 条 | P1 |
| ST-ROUTER-07 | listener 通知 | 注册 listener | 发布事件 | listener 被调用 | P1 |
| ST-ROUTER-08 | remove listener | 移除后发布 | 查 | 不再通知 | P2 |
| ST-ROUTER-09 | reset 清空 | 发布后 reset | 查 | 缓冲空/焦点重置 | P0 |
| ST-ROUTER-10 | put_nowait 兼容 | executor 调用 | 发布 | 等价于 publish | P1 |

### ST-TREEVIEW 树视图（tree_view）

| 用例 ID | 功能点 | 前置条件 | 测试步骤 | 预期结果 | 优先级 |
|---------|--------|----------|----------|----------|--------|
| ST-TV-01 | 树初始化 | init_tree | 检查 | root 节点显示 | P0 |
| ST-TV-02 | pending 图标 | 新建节点 | 渲染 | ○ 图标 | P2 |
| ST-TV-03 | running 图标+spinner | running 状态 | 渲染 | spinner 帧 | P1 |
| ST-TV-04 | done 图标 | done 状态 | 渲染 | ✓ + elapsed | P0 |
| ST-TV-05 | error 图标+信息 | error 状态 | 渲染 | ✗ + 错误文本 | P0 |
| ST-TV-06 | 焦点高亮 | 设焦点 | 渲染 | ► 标记 | P1 |
| ST-TV-07 | 焦点下移 | move_focus(1) | 查指针 | 移到下一节点 | P1 |
| ST-TV-08 | 焦点上移 | move_focus(-1) | 查指针 | 移到上一节点 | P1 |
| ST-TV-09 | 统计 | 多节点 | stats() | total/done/error 正确 | P0 |
| ST-TV-10 | 重置 | reset | 渲染 | 恢复等待状态 | P0 |

### ST-FOCUS 焦点流（focus_stream）

| 用例 ID | 功能点 | 前置条件 | 测试步骤 | 预期结果 | 优先级 |
|---------|--------|----------|----------|----------|--------|
| ST-FS-01 | token 累积 | 多 TokenEvent | 渲染 | 文本连续拼接 | P0 |
| ST-FS-02 | thinking 折叠 | ThinkingEvent | 渲染 | ▸ 折叠头 | P1 |
| ST-FS-03 | thinking 展开 | expand_last | 渲染 | ▾ 展开内容 | P1 |
| ST-FS-04 | 工具调用渲染 | ToolCallEvent | 渲染 | → 名称(参数) | P0 |
| ST-FS-05 | 工具成功渲染 | ToolResult is_error=False | 渲染 | ← 结果 dim | P0 |
| ST-FS-06 | 工具错误渲染 | ToolResult is_error=True | 渲染 | ← 结果 红色 | P0 |
| ST-FS-07 | 派发渲染 | DelegationEvent | 渲染 | 派发到 Lx(path) | P0 |
| ST-FS-08 | 完成状态 | done 事件 | 渲染 | ✓ done [时间] | P1 |
| ST-FS-09 | 历史回放 | replay_history | 渲染 | 替换为历史内容 | P1 |
| ST-FS-10 | 清空 | clear | 渲染 | 空白 | P0 |

### ST-INPUT 任务输入（task_input）

| 用例 ID | 功能点 | 前置条件 | 测试步骤 | 预期结果 | 优先级 |
|---------|--------|----------|----------|----------|--------|
| ST-IN-01 | placeholder 加载 | 挂载 | 检查 | 含 @tree 示例 | P2 |
| ST-IN-02 | 获取文本 | 输入文本 | get_text | 返回输入 | P0 |
| ST-IN-03 | 清空 | clear | 检查 | 文本为空 | P0 |
| ST-IN-04 | ctrl+enter 提交 | 输入+按键 | 触发 | action_submit_task | P0 |

### ST-ADAPTER 适配器（adapter）

| 用例 ID | 功能点 | 前置条件 | 测试步骤 | 预期结果 | 优先级 |
|---------|--------|----------|----------|----------|--------|
| ST-AD-01 | 状态事件→树 | publish NodeStatus | 检查 | TreeView 更新 | P0 |
| ST-AD-02 | 焦点事件→流 | publish 对焦事件 | 检查 | FocusStream 渲染 | P0 |
| ST-AD-03 | 自动跟随指针 | auto-follow | 检查 | 树焦点指针更新 | P1 |
| ST-AD-04 | 手动切换+回放 | set_focus | 检查 | 流回放历史 | P0 |
| ST-AD-05 | 非焦点事件忽略 | publish 他节点 | 检查 | 流不渲染 | P1 |

### ST-APP 应用交互（app）

| 用例 ID | 功能点 | 前置条件 | 测试步骤 | 预期结果 | 优先级 |
|---------|--------|----------|----------|----------|--------|
| ST-APP-01 | 三栏布局 | 挂载 | 检查 | 树/流/报告均存在 | P0 |
| ST-APP-02 | ctrl+q 退出 | 运行中 | 按键 | 应用退出 | P0 |
| ST-APP-03 | ctrl+t 聚焦树 | 运行中 | 按键 | TreeView 获焦 | P1 |
| ST-APP-04 | ctrl+i 聚焦输入 | 运行中 | 按键 | TaskInput 获焦 | P1 |
| ST-APP-05 | ctrl+l 清空 | 运行中 | 按键 | 树/流/报告清空 | P0 |
| ST-APP-06 | ctrl+f 切换跟随 | 运行中 | 按键 | auto-follow 翻转 | P1 |
| ST-APP-07 | 任务提交→执行 | 输入+ctrl+enter | 等待 | 执行完成+报告 | P0 |
| ST-APP-08 | 报告渲染 | 执行完成 | 检查 | Markdown 显示结果 | P0 |
| ST-APP-09 | 状态栏更新 | 执行 | 检查 | sub_title 含状态 | P2 |
| ST-APP-10 | 空提交忽略 | 空输入 | 提交 | 不执行 | P1 |

### ST-CLI 命令行（cli）

| 用例 ID | 功能点 | 前置条件 | 测试步骤 | 预期结果 | 优先级 |
|---------|--------|----------|----------|----------|--------|
| ST-CLI-01 | 位置参数→CLI | argv 含 task | main() | _run_cli 被调用 | P0 |
| ST-CLI-02 | 无参数→TUI | argv 空 | main() | TreeApp.run | P0 |
| ST-CLI-03 | --tui 强制 | argv 含 --tui+task | main() | TreeApp.run | P0 |
| ST-CLI-04 | --model | 指定 | main() | model 传入 | P1 |
| ST-CLI-05 | --leaf-model | 指定 | main() | leaf_model 传入 | P1 |
| ST-CLI-06 | --max-depth | 指定 | main() | max_depth 传入 | P1 |
| ST-CLI-07 | env 覆盖默认 | 设环境变量 | main() | 用 env 值 | P1 |
| ST-CLI-08 | 默认模型 | 无 env | main() | deepseek-v4-pro | P2 |

### ST-AGENT Agent 构建（tree_agent）

| 用例 ID | 功能点 | 前置条件 | 测试步骤 | 预期结果 | 优先级 |
|---------|--------|----------|----------|----------|--------|
| ST-AG-01 | 返回 CompiledStateGraph | 任意 | create_tree_agent | isinstance 通过 | P0 |
| ST-AG-02 | max_depth=0 叶 | depth 0 | 构建 | 返回图 | P1 |
| ST-AG-03 | max_depth=3 递归 | depth 3 | 构建 | 返回图 | P1 |
| ST-AG-04 | tools 传入 | 带 tool | 构建 | 不报错 | P1 |
| ST-AG-05 | system_prompt 覆盖 | 自定义 | 构建 | 不报错 | P2 |

---

## 3. 缺陷管理
- 每个失败用例记录：用例 ID / 实际结果 / 期望结果 / 严重度 / 复现步骤
- P0 阻断发布，P1 限时修复，P2 排期处理

## 4. 执行命令
```
PYTHONPATH=src python3 tests/system/system_tests.py            # 全量
PYTHONPATH=src python3 tests/system/system_tests.py --list    # 清单
PYTHONPATH=src python3 tests/system/system_tests.py --only 15 # 单跑
PYTHONPATH=src python3 tests/system/system_tests.py --group PARSE  # 按组
```

## 5. 度量指标
- 用例总数 / 通过数 / 失败数 / 阻断数
- 按功能域统计覆盖率
- 按优先级统计通过率
