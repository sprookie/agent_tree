# Agent Harness 模型数据流处理分析

本文档详细分析三个 agent harness 框架如何处理 LLM 返回的数据流。

---

## 1. CodeWhale (Rust + Tokio) — 19 家 LLM 提供商，SSE 逐字节解析

### 1.1 架构概览

CodeWhale 的 HTTP 客户端层在 `crates/tui/src/client/` 中，由 `DeepSeekClient` 统一管理，支持 19 家提供商（DeepSeek、OpenAI、Anthropic、NVIDIA NIM、Volcengine、Ollama 等），全部走 OpenAI 兼容的 `/v1/chat/completions` 端点。

### 1.2 流式请求流程

核心文件：`crates/tui/src/client/chat.rs:182-458`

#### 步骤 1 — 构建请求体

```
LLMRequest → build_chat_messages_for_request_and_provider()
→ JSON body: { model, messages, tools, tool_choice, stream: true, stream_options: { include_usage: true }, ...}
→ apply_reasoning_effort() — 不同提供商有不同的 thinking 字段
→ sanitize_thinking_mode_messages() — 确保 assistant tool_call 消息保留 reasoning_content
```

#### 步骤 2 — 发起 HTTP POST

```rust
let response = self.send_with_retry(|| self.http_client.post(&url).json(&body)).await?;
```

- `send_with_retry()` 包含指数退避 + jitter 重试（带 `LlmError` 分类：RateLimited, ServerError, NetworkError, ContextLengthError 等 11 种）
- 连接超时 45s (`stream_open_timeout()`)，空闲超时 300s (`stream_idle_timeout()`)

#### 步骤 3 — 逐字节消费 SSE 流

```rust
let byte_stream = response.bytes_stream();
async_stream::stream! {
    yield Ok(StreamEvent::MessageStart { ... });  // 合成事件
    loop {
        let chunk = tokio::timeout(idle, byte_stream.next()).await?;
        byte_buf.extend_from_slice(&chunk);
        // 按行分割 buf，找 \n 边界
        while let Some(newline_pos) = byte_buf.iter().position(|&b| b == b'\n') {
            let line = String::from_utf8_lossy(&byte_buf[..end]);
            if line.is_empty() {
                // 空行 = 事件边界
                let data = std::mem::take(&mut line_buf);
                parse_sse_data_frame(&data, &mut content_index, ...);
            }
            if let Some(data) = line.strip_prefix("data: ") {
                line_buf.push_str(data);  // 累积 data 行
            }
        }
    }
    yield Ok(StreamEvent::MessageStop);
}
```

**关键防护机制：**

| 防护 | 值 | 说明 |
|---|---|---|
| `MAX_SSE_BUF` | 10MB | 防止畸形流无限增长 |
| `SSE_BACKPRESSURE_HIGH_WATERMARK` | 8MB | 超过后 sleep 3ms 让下游消费 |
| `SSE_MAX_LINES_PER_CHUNK` | 256 | 防止一次处理太多行导致饥饿 |

#### 步骤 4 — SSE data 解析 (`parse_sse_data_frame`, chat.rs:2202-2227)

```
字符串 'data: {...}' → serde_json::from_str::<Value>() → parse_sse_chunk()
```

#### 步骤 5 — 核心状态机 (`parse_sse_chunk`, chat.rs:2229-2400)

这是 CodeWhale 流式处理最关键的代码。它维护了 4 个可变状态：

| 状态变量 | 类型 | 作用 |
|---|---|---|
| `content_index` | `u32` | 当前内容块的序号（跨越文本/思考/工具调用的递增计数器） |
| `text_started` | `bool` | 是否已发送 ContentBlockStart{Text} |
| `thinking_started` | `bool` | 是否已发送 ContentBlockStart{Thinking} |
| `tool_indices` | `HashMap<u32, u32>` | OpenAI 的 `tool_calls[].index` → 本地 content_index 的映射 |

**对每个 SSE chunk 的处理逻辑：**

```rust
for choice in choices {
    let delta = choice.get("delta");
    let finish_reason = choice.get("finish_reason");

    // 1. 推理内容处理 (reasoning_content)
    if is_reasoning_model && reasoning_text {
        if !thinking_started {
            emit ContentBlockStart{Thinking}
        }
        emit ContentBlockDelta{ThinkingDelta}
    }

    // 2. 普通文本处理 (content)
    if content {
        if thinking_started {
            emit ContentBlockStop;  // 关闭思考块
            content_index += 1;
        }
        if !text_started {
            emit ContentBlockStart{Text}
        }
        emit ContentBlockDelta{TextDelta}
    }

    // 3. 工具调用处理 (tool_calls[])
    for tc in tool_calls {
        if !tool_indices.has(tc.index) {
            // 首次遇到该工具调用 → 关闭文本/思考块 → 开始新块
            if text_started { emit ContentBlockStop; content_index += 1; }
            if thinking_started { emit ContentBlockStop; content_index += 1; }

            let block_index = content_index;
            let id = tc.id.unwrap_or_else(|| format!("call_{block_index}"));
            emit ContentBlockStart{ToolUse { id, name, input: {} }}
            content_index += 1;
        }
        emit ContentBlockDelta{InputJsonDelta}  // 流式 JSON 片段
    }
}
```

#### 步骤 6 — 引擎层事件分发 (`core/engine/turn_loop.rs`)

Engine 消费 `StreamEvent` 流：

```rust
let stream = client.handle_chat_completion_stream(request).await?;
while let Some(event) = stream.next().await {
    match event {
        ContentBlockStart  → 引擎记录块类型 (Text/Thinking/ToolUse)
        ContentBlockDelta  → 增量追加到文本/推理缓冲区 或 工具 JSON 缓冲区
        ContentBlockStop   → 关闭当前块的缓冲区
        MessageDelta       → 更新 usage (输入/输出 token 计数)
        MessageStop        → 流结束，收集解析出的工具调用
    }
}
```

### 1.3 工具调用解析与执行 (`dispatch.rs`)

引擎在拿到完整流之后：

```rust
parse_parallel_tool_calls(content_blocks)
→ 将 ContentBlockDelta 的 InputJsonDelta 片段拼接成完整 JSON
→ serde_json 解析为 ToolCall { name, input }
→ parse_tool_input() 修复常见 JSON 错误（尾随逗号、未闭合的括号等）
→ 按 parallel/multi_tool_use.parallel 分组为 ToolExecutionBatch
→ 通过 FuturesUnordered 并发执行（只读工具并行，有副作用的串行）
→ 将 ToolResult 追加到 session.messages
→ 回到 turn_loop 顶部开始下一轮
```

### 1.4 重试和容错体系

| 机制 | 说明 |
|---|---|
| **透明 SSE 重试 (Phase 3)** | 流在产生任何内容之前中断 → 静默重新发起完全相同的请求（最多 3 次） |
| **普通流重试** | 流中断后，如果已有部分输出则上报给用户 |
| **上下文溢出恢复** | `MAX_CONTEXT_RECOVERY_ATTEMPTS(2)` 紧急削减历史 |
| **Doom loop 检测** | 3 次连续相同的工具调用 → 阻塞 (`loop_guard.rs:222`) |
| **连续失败警告** | 3 次连续工具失败 → 记录警告，8 次 → 终止 |
| **前缀缓存稳定性** | 每轮检查 system_prompt + tools 的 SHA256 指纹，给 UI 发送事件通知 |

---

## 2. OpenCode (TypeScript + Effect) — 协议路由架构

### 2.1 整体架构

OpenCode 的 `@opencode-ai/llm` 包采用了独特的 **四轴路由设计**（`packages/llm/src/route/`）：

```ts
Route.make({
  protocol: OpenAIChat.protocol,      // 协议（OpenAI/Antropic/Bedrock/Gemini）
  endpoint: Endpoint.path("/chat/completions"),
  auth: Auth.bearer(),
  framing: Framing.sse,                // SSE 或 WebSocket 等
  transport: HttpTransport.sseJson,    // HTTP JSON POST + SSE 响应
})
```

**核心设计思想**：每个提供商的差异只体现在这 4 个维度的组合。DeepSeek、TogetherAI、Cerebras、Fireworks 等全部复用 `OpenAIChat.protocol`，各自只替换 endpoint 和 auth。

```
packages/llm/src/
├── schema/          # 统一的 LLM 数据模型 (messages, events, errors, options)
├── route/           # 四轴路由抽象 (client, executor, protocol, endpoint, auth, framing, transport)
├── protocols/       # 协议实现 (openai-chat, anthropic-messages, gemini, bedrock-converse, ...)
│   └── utils/       # 协议共享工具 (tool-stream, lifecycle, cache, ...)
├── providers/       # 提供商 facade (openai, anthropic, google, azure, ...)
└── ...
```

### 2.2 统一的事件流模型 (`schema/events.ts`)

所有协议的输出都转化为统一的 `LLMEvent`：

| LLMEvent | 含义 |
|---|---|
| `step-start` | 新一轮 LLM 调用开始 |
| `text-start / text-delta / text-end` | 流式文本块 |
| `reasoning-start / reasoning-delta / reasoning-end` | 流式推理内容（o1 等模型） |
| `tool-input-start / tool-input-delta / tool-input-end` | 流式工具调用参数 |
| `tool-call` | 完整的工具调用（参数已解析为 JSON 对象） |
| `tool-result` | 工具执行结果 |
| `tool-error` | 工具执行错误 |
| `step-finish` | LLM 调用结束，含 usage |
| `finish` | 最终终端事件 |
| `provider-error` | 提供商层面错误 |

### 2.3 协议层实现 — 以 OpenAI Chat 为例 (`protocols/openai-chat.ts`)

#### 请求 Lowering（构建 provider-native body）

```ts
fromRequest(LLMRequest) → OpenAIChatBody {
  model, stream: true, stream_options: { include_usage: true },
  messages, tools, tool_choice, reasoning_effort,
  max_tokens, temperature, top_p, ...
}
```

- `lowerMessages()` 将通用 `LLMRequest.messages` → OpenAI `[{role, content}]` 格式
- `lowerTool()` 将 `ToolDefinition` → `{ type: "function", function: { name, description, parameters } }`
- **不支持的内容（如图片）在协议层明确报错**，不静默忽略

#### 流式解析（状态机）

```ts
type ParserState = {
  tools: ToolStream.State<number>       // 按 content_block index 累积的工具调用
  toolCallEvents: LLMEvent[]            // 累积的最终 tool-call 事件
  lifecycle: Lifecycle.State            // text/reasoning 的 start/delta/end 生命周期
  usage?: Usage
  finishReason?: FinishReason
}

// 每个 SSE chunk 都通过此函数
step(state: ParserState, event: OpenAIChatEvent) → [newState, LLMEvent[]]
```

**关键：每个数据 chunk 都转化为统一的 `LLMEvent`：**

```
OpenAI delta.content           → LLMEvent.textDelta({ id: "text-0", text })
OpenAI delta.reasoning_content → LLMEvent.reasoningDelta({ id: "reasoning-0", text })
OpenAI delta.tool_calls[]      → LLMEvent.toolInputStart / toolInputDelta
                                   → 累积后: toolInputEnd + toolCall({ id, name, input })
OpenAI usage                   → Usage({ inputTokens, outputTokens, cacheReadInputTokens, ... })
OpenAI finish_reason           → LLMEvent.stepFinish + LLMEvent.finish
```

### 2.4 ToolStream — 工具流式累积器 (`protocols/utils/tool-stream.ts`)

这是专门处理流式工具调用的独立、可复用组件：

```ts
// 开始一个新工具调用（用于有显式 start 事件的协议，如 Anthropic, Bedrock）
ToolStream.start(tools, key, { id, name })

// 追加参数并开始（用于 OpenAI Chat，id/name 可能在第一个 delta 才出现）
ToolStream.appendOrStart(route, tools, key, { id?, name?, text })

// 追加参数到已存在的工具（用于 Anthropic content_block_delta）
ToolStream.appendExisting(route, tools, key, text)

// 完成一个工具调用 — 解析 JSON 并发出 tool-call 事件
ToolStream.finish(route, tools, key)

// 以权威输入完成（OpenAI Responses response.output_item.done）
ToolStream.finishWithInput(route, tools, key, input)

// 一次性完成所有待处理的工具调用（OpenAI Chat 的 finish_reason）
ToolStream.finishAll(route, tools)
```

内部数据结构：
```ts
interface PendingTool {
  id: string              // 工具调用 ID
  name: string            // 工具名
  input: string           // 原始 JSON 字符串（增量拼接中）
  providerExecuted?: boolean  // 是否由提供商端执行
  providerMetadata?: any      // 提供商特定元数据
}
```

### 2.5 Lifecycle — 生命周期管理器 (`protocols/utils/lifecycle.ts`)

管理文本和推理块的 start/delta/end 语义，确保不会出现重复的 start 事件：

```ts
Lifecycle.textDelta(state, events, id, text)
  → 如果 !state.text.has(id): 先发出 textStart + 将 id 加入集
  → 发出 textDelta

Lifecycle.reasoningDelta(state, events, id, text)
  → 如果 !state.reasoning.has(id): 先发出 reasoningStart + 将 id 加入集
  → 发出 reasoningDelta

Lifecycle.finish(state, events, { reason, usage })
  → 关闭所有未关闭的 reasoning 和 text 块
  → 发出 stepFinish + finish
```

### 2.6 执行器层 (`route/executor.ts`)

```ts
RequestExecutor.execute(httpRequest) → Effect<HttpClientResponse, LLMError>
```

特性：
- 最多 2 次自动重试
- 指数退避 (exponential backoff) + jitter（基础 500ms，最大 10s）
- **敏感信息自动脱敏**：Authorization、api-key、token、signature 等在日志中显示为 `<redacted>`
- URL 查询参数中短键名 (`key`, `sig`) 的红化
- JSON body 中敏感字段的自动红化
- 状态→错误映射：`429→RateLimit`, `401/403→Authentication`, `503/529→ProviderInternal` 等
- 支持 OpenAI 和 Anthropic 两种格式的限流头解析 (`x-ratelimit-*`, `anthropic-ratelimit-*`)

### 2.7 会话处理器层 (`packages/opencode/src/session/processor.ts`)

这是最终消费统一 `LLMEvent` 的地方，将协议输出写入会话持久化：

```ts
handleEvent(LLMEvent) → switch value.type {
  "reasoning-start"    → createPart(type: "reasoning"), emit V2 event
  "reasoning-delta"    → append delta to part
  "reasoning-end"      → finalize part

  "tool-input-start"   → ensureToolCall() 创建待处理的 tool part
  "tool-input-delta"   → 追加 raw JSON 到 toolCall.raw
  "tool-input-end"     → 标记 inputEnded

  "tool-call"          → 解析完整输入, 标记 running, doom loop 检测
  "tool-result"        → completeToolCall() 写入 output, 图片归一化处理
  "tool-error"         → failToolCall() 标记 error 状态

  "text-start/delta/end" → 类似推理处理
  "step-start"         → 快照记录, 确保 V2 assistant message
  "step-finish"        → usage 记录, close open reasoning/text
  "finish"             → 最终 completion, 记录输出 token
  "provider-error"     → 抛出为异常
}
```

**Doom loop 检测**（processor.ts:518-540）：
```ts
// 最近 3 次工具调用都是同一个 name 且相同 input → 触发 doom loop 权限检查
if (recentParts.length === 3 &&
    recentParts.every(p => p.tool === value.name && JSON.stringify(p.input) === JSON.stringify(input))) {
  yield* permission.ask({ permission: "doom_loop", ... })
}
```

### 2.8 架构总结

```
用户调用 LLM.stream()
  ↓
LLMRequest → Route.compile()
  ↓
Protocol.body.from() → 构建 provider-native body
  ↓
Auth.sign() → 签名/添加 header
  ↓
Transport.prepare() → 构建 HttpClientRequest
  ↓
Executor.execute() → 发送 HTTP 请求（带重试和脱敏）
  ↓
Framing.frame() → SSE 解码（按行分割）
  ↓
Protocol.stream.step() → provider-native event → LLMEvent（状态机）
  ↓
Protocol.stream.onHalt() → 最终事件刷盘
  ↓
SessionProcessor.handleEvent() → 持久化到 DB + UI 更新
```

---

## 3. LangChain DeepAgents — 基于 LangGraph 的中间件架构

### 3.1 核心架构

DeepAgents 的核心循环与上述两者本质相同，**但将整个调用流程包裹为 LangGraph 的状态图**：

```
用户消息 → createAgent graph 节点 → LLM 调用 (model node)
  → 有 tool_calls? → 执行工具 (tool node)
  → 将结果追加到状态 → 回到 model node
  → 无 tool_calls? → 结束，返回最终状态
```

**DeepAgents 和 LangChain langchain/agents 的关系**：
- `langchain` 的 `createAgent` 是通用 agent harness（模型 + 工具 + 中间件）
- `deepagents` 的 `createDeepAgent` 是对 `createAgent` 的二次封装，预装了文件系统、摘要、子代理、记忆、技能等中间件

### 3.2 数据流链路

```
用户调用 agent.invoke() 或 agent.stream()
    ↓
LangGraph StateGraph 运行
    ↓
Middleware 链（在执行前后钩入）
    ↓
LangChain ChatModel.invoke() → 实际的 HTTP API 调用
    ↓
LangChain LCEL / LangGraph 内部已封装解析
    ↓
统一的 LangChain ToolMessage / AIMessage 格式
    ↓
自动或手动处理 tool_calls → 执行 → 追加 ToolMessage → 重新调用模型
```

**关键差异**：DeepAgents **没有自己实现底层 SSE 解析**。它将此委托给 LangChain 框架的 `@langchain/core` ChatModel 类。每个提供商（OpenAI、Anthropic、Google、Bedrock 等）的 ChatModel 都封装了自己的 HTTP 客户端和流式响应解析。

LangChain 的 ChatModel 会输出统一的 `AIMessage` 格式：

```ts
// 文本响应
AIMessage { content: "...", tool_calls: undefined }

// 工具调用响应
AIMessage {
  content: "",
  tool_calls: [{
    id: "call_1",
    name: "search",
    args: { query: "..." }
  }]
}

// 工具结果（用户侧追加到消息列表）
ToolMessage({ tool_call_id: "call_1", content: "搜索结果..." })
```

### 3.3 中间件切面

DeepAgents 的核心创新是**中间件栈**。中间件可以在以下切面钩入：

| 钩子点 | 触发时机 | 常见用途 |
|---|---|---|
| `beforeModel` | 调用模型之前 | 摘要、上下文压缩、消息注入 |
| `afterModel` | 模型返回之后 | 记录日志、注入记忆、格式校验 |
| `wrapModelCall` | 包装整个 LLM 调用 | 重试、限流、降级 |
| `wrapToolCall` | 拦截每个工具调用 | 权限检查、审批、PII 清除 |

### 3.4 默认中间件栈（DeepAgents 主 agent）

按执行顺序从上到下：

| 顺序 | 中间件 | 功能 |
|---|---|---|
| 1 | `TodoListMiddleware` | 任务列表跟踪工具 (`write_todos`) |
| 2 | `SkillsMiddleware` | 技能按需加载（若配置了 `skills`） |
| 3 | `FilesystemMiddleware` | ls/read_file/write_file/edit_file/glob/grep |
| 4 | `SubAgentMiddleware` | 子代理 `task` 工具 |
| 5 | `SummarizationMiddleware` | 对话历史压缩 |
| 6 | `PatchToolCallsMiddleware` | 修复中断或取消的工具调用 |
| 7 | `AsyncSubAgentMiddleware` | 异步子代理（若配置） |
| 8 | 用户自定义 middleware | 额外传入的中间件 |
| 9 | Harness profile 扩展 | 基于模型的配置 |
| 10 | `AnthropicPromptCachingMiddleware` | 为 Anthropic 模型启用缓存前缀 |
| 11 | `MemoryMiddleware` | `AGENTS.md` 持久记忆注入 |
| 12 | `HumanInTheLoopMiddleware` | 人工审批拦截（若配置了 `interruptOn`） |

### 3.5 流式输出 API

DeepAgents 通过 LangGraph 的 `streamEvents` API（v3）提供丰富的流式投影：

```ts
const stream = await agent.streamEvents(input, { version: "v3" });

// 逐消息获取文本增量
for await (const message of stream.messages) {
  for await (const delta of message.text) {
    process.stdout.write(delta);
  }
}

// 推理内容
for await (const message of stream.messages) {
  for await (const delta of message.reasoning) {
    process.stdout.write(`[thinking] ${delta}`);
  }
}

// 工具调用流式参数
for await (const message of stream.messages) {
  for await (const chunk of message.toolCalls) {
    console.log("tool input chunk:", chunk);
  }
}

// 工具执行的完整生命周期（调用、执行、结果）
for await (const call of stream.toolCalls) {
  console.log(call.name, call.input);
  console.log(await call.output);
}

// 子代理流
for await (const subagent of stream.subgraphs) {
  for await (const message of subagent.messages) {
    for await (const token of message.text) {
      process.stdout.write(token);
    }
  }
}

// 状态快照和最终输出
for await (const snapshot of stream.values) { console.log(snapshot); }
const finalState = await stream.output;
```

流式投影总结：

| 投影 | 用途 |
|---|---|
| `stream.messages` | 每个 LLM 调用的消息流 |
| `message.text` | 文本增量 + 最终文本 |
| `message.reasoning` | 推理增量 |
| `message.toolCalls` | 工具调用参数增量 |
| `message.output` | LLM 调用完成后的最终消息 |
| `message.usage` | Token 使用量 |
| `stream.toolCalls` | 工具执行生命周期（输入、输出、错误） |
| `stream.values` | Agent 状态快照 |
| `stream.output` | 最终 agent 状态 |
| `stream.subgraphs` | 嵌套图运行（子代理） |
| `stream.extensions` | 自定义转换器投影 |

---

## 4. 三者的关键区别对照

| 方面 | CodeWhale | OpenCode (@opencode-ai/llm) | DeepAgents |
|---|---|---|---|
| **语言/框架** | Rust + Tokio + reqwest | TypeScript + Effect 3.x | TypeScript + LangChain + LangGraph |
| **SSE 解析位置** | 自实现的逐行解析器 (`parse_sse_chunk`) | 分协议的状态机 (`Protocol.stream.step`) | LangChain ChatModel 内部封装 |
| **工具调用累积方式** | 可变 HashMap 状态 (`tool_indices`) | `ToolStream` 抽象（通用工具累积器） | LangGraph 的运行状态 |
| **提供商适配方式** | 全部走 OpenAI Chat API (19 家) | 每个协议独立实现 (6+ protocols) | `provider:model_name` 字符串解析 |
| **重试机制** | 自实现指数退避 + 透明 SSE 重试 (3次) | `RequestExecutor` (2次重试 + 限流) | `modelRetryMiddleware` / `toolRetryMiddleware` |
| **工具调度** | 引擎通道架构: 读并行+写串行 | Effect `FiberSet` 或调用方手动管理 | 中间件的 `wrapToolCall` 钩子 |
| **上下文管理** | 自实现 token 估算 + 自动 compaction | 会话消息 V2 系统，按需 compaction | SummarizationMiddleware + MemoryMiddleware |
| **流式 API 形式** | Async Rust Stream trait | Effect `Stream<LLMEvent>` | LangGraph streamEvents (AsyncGenerator) |
| **错误分类** | `LlmError` 11 种变体 | `LLMError` 8 种原因 (InvalidRequest, RateLimit 等) | LangChain 框架层的异常体系 |
| **反压控制** | 自实现 (8MB 水位线 + sleep) | Effect Stream 的反压传播 | LangGraph 的 Pregel 状态管理 |

### 数据流关键差异图示

#### CodeWhale 数据流
```
HTTP bytes → byte_stream → line split → SSE {data: "..."} → serde_json
→ parse_sse_chunk(state: &mut HashMap) → StreamEvent (ContentBlockStart/Delta/Stop)
→ Engine stream.next() → 业务逻辑分类处理
```

#### OpenCode 数据流
```
HTTP bytes → Framing.sse (line split) → Schema.decode(OpenAIChatEvent)
→ Protocol.stream.step(state) → (newState, LLMEvent[])
→ SessionProcessor.handleEvent(LLMEvent) → 持久化 + UI
```

#### DeepAgents 数据流
```
agent.invoke() → LangGraph StateGraph → Middleware chain
→ LangChain ChatModel.invoke() → (内部 SSE 解析，不可见)
→ AIMessage / ToolMessage (统一格式)
→ Middleware.wrapToolCall → 执行 → ToolMessage 追加到 state
→ state.messages 自动循环
→ 流式通过 streamEvents API 对外暴露
```

---

## 5. DeepAgents 调用指南

### 5.1 最简示例

```ts
import { createDeepAgent } from "deepagents";
import { tool } from "langchain";
import { z } from "zod";

const getWeather = tool(
  async ({ city }) => `It's always sunny in ${city}!`,
  {
    name: "get_weather",
    schema: z.object({ city: z.string() }),
  },
);

const agent = createDeepAgent({
  model: "openai:gpt-5.4",
  systemPrompt: "You are a helpful assistant",
  tools: [getWeather],
});

// 同步调用
const result = await agent.invoke({
  messages: [{ role: "user", content: "东京天气怎么样？" }],
});
console.log(result.messages.at(-1).content);
```

### 5.2 流式调用

```ts
// 方式 1: streamEvents (最丰富的投影)
const stream = await agent.streamEvents(
  { messages: [{ role: "user", content: "搜索 AI 新闻并总结" }] },
  { version: "v3" }
);

for await (const message of stream.messages) {
  for await (const token of message.text) {
    process.stdout.write(token);
  }
}

// 方式 2: stream (简单的状态快照)
const stream2 = await agent.stream(
  { messages: [{ role: "user", content: "..." }] },
  { streamMode: "values" }
);
for await (const chunk of stream2) {
  console.log(chunk.messages.at(-1));
}
```

### 5.3 完整自定义配置

```ts
const agent = createDeepAgent({
  model: "anthropic:claude-sonnet-4-6",

  // 文件系统后端
  backend: new StateBackend(),

  // 自定义工具
  tools: [mySearchTool, myAPITool],

  // 持久记忆（AGENTS.md 文件）
  memory: ["./AGENTS.md"],

  // 按需技能
  skills: ["./skills/"],

  // 自定义子代理
  subagents: [{
    name: "researcher",
    description: "搜索和汇总的子代理",
    systemPrompt: "Use the search tool to research...",
    tools: [searchTool],
    model: "openai:gpt-5.4",
  }],

  // 文件系统权限控制
  permissions: [
    { operations: ["read"], paths: ["/workspace/**"], mode: "allow" },
    { operations: ["write"], paths: ["/workspace/.env"], mode: "deny" },
  ],

  // 人工审批点
  interruptOn: { writeFile: true, execute: true },

  // 额外中间件
  middleware: [customMiddleware],
});
```

### 5.4 自定义中间件 —— 拦截底层数据流

如果你需要绕过 DeepAgents 的封装直接控制 LLM 调用：

```ts
import { createAgent, createMiddleware, initChatModel } from "langchain";

const model = await initChatModel("openai:gpt-5.4");

const customStreamMiddleware = createMiddleware({
  name: "CustomStreamMiddleware",
  beforeModel: async (state, runtime) => {
    // 在这里可以读取/修改发往模型的 messages
    console.log("Sending to model:", state.messages.length, "messages");
    return state;
  },
  wrapToolCall: async (request, handler) => {
    // 自定义工具调用截断逻辑
    console.log("Tool call:", request.toolCall.name);
    const result = await handler(request);
    console.log("Tool result:", result);
    return result;
  },
});

const agent = createAgent({
  model,
  tools: [...],
  middleware: [customStreamMiddleware],
});
```

### 5.5 多工具并发调用示例

DeepAgents 自动处理并发工具调用，无需手动编排：

```ts
import { createDeepAgent, StateBackend } from "deepagents";
import { tool } from "langchain";
import { z } from "zod";

const searchWeb = tool(..., { name: "search_web", schema: z.object({ query: z.string() }) });
const fetchPage = tool(..., { name: "fetch_page", schema: z.object({ url: z.string() }) });
const saveNote  = tool(..., { name: "save_note", schema: z.object({ content: z.string() }) });

const agent = createDeepAgent({
  model: "anthropic:claude-sonnet-4-6",
  tools: [searchWeb, fetchPage],           // 只读工具
  backend: new StateBackend(),              // 提供 write_file 等
});
```

---

---

## 6. 工具调用的提取、状态管理与 TUI 展示 — 三框架逐行对比

本章是全文核心，详细拆解三个框架如何从原始 SSE 字节流中**识别并提取**工具调用信息、如何管理工具调用的**生命周期状态**（pending → running → completed/error）、以及最终如何在 **TUI** 中渲染展示。

### 6.1 CodeWhale — 从 SSE 字节到 TUI 卡片

#### 6.1.1 原始 SSE 提取层（核心文件: `client/chat.rs:2229-2450`）

CodeWhale 的 SSE 解析器 `parse_sse_chunk` 维护一个**手工管理的可变状态机**，用 4 个 `&mut` 引用在函数间传递：

```rust
fn parse_sse_chunk(
    chunk: &Value,                // serde_json 解析后的单个 SSE data
    content_index: &mut u32,      // 全局递增的内容块序号
    text_started: &mut bool,      // 是否已发送 Text ContentBlockStart
    thinking_started: &mut bool,  // 是否已发送 Thinking ContentBlockStart
    tool_indices: &mut HashMap<u32, u32>,  // OpenAI index → 本地 content_index
    is_reasoning_model: bool,
) -> Vec<StreamEvent>
```

**工具调用的提取分两步走：**

**第一步：首次遇到该工具调用时（`tool_indices` 中无此 index）**
```rust
// 关闭当前活动的文本/思考块
if *text_started    { emit ContentBlockStop; content_index += 1; }
if *thinking_started { emit ContentBlockStop; content_index += 1; }

// 创建新块
let block_index = *content_index;
let id = tc.id.or_else(|| Some(format!("call_{block_index}")));
let name = tc.function.name.unwrap_or("unknown").to_string();

tool_indices.insert(tc_index, block_index);

emit ContentBlockStart {
    index: block_index,
    content_block: ContentBlockStart::ToolUse { id, name, input: json!({}), caller }
};
emit ContentBlockDelta {
    index: block_index,
    delta: Delta::InputJsonDelta { partial_json: args_string }
};
```

**第二步：后续的同一工具调用（追加 JSON 片段）**
```rust
// tool_indices 中已有映射
let block_index = tool_indices[tc_index];
emit ContentBlockDelta {
    index: block_index,
    delta: Delta::InputJsonDelta { partial_json: next_args }
};
```

**关键设计：id 缺失时的回退策略** — 有些上游代理在第一个 chunk 中不提供 `id`，此时以 `call_{block_index}` 作为回退 id。这个值使用 `content_index` 而不是 `tc_index`，因为 `content_index` 在一次响应中是全局唯一的，避免了并行工具调用时的 id 冲突。

#### 6.1.2 事件流到引擎（`turn_loop.rs:431-850`）

引擎消费 SSE 流的完整格式：
```
ContentBlockStart{ToolUse{id, name, input}}    → 记录到 tool_uses Vec
ContentBlockDelta{InputJsonDelta{partial_json}}  → 追加到 input_buffer
ContentBlockStop{index}                          → 触发 ToolCallStarted 事件
```

**关键设计决策：ToolCallStarted 延迟到 ContentBlockStop 才发出**

不在 `ContentBlockStart{ToolUse}` 时发送工具调用事件，因为模型在 Start 时传来的 input 永远是 `json!({})` 占位符。若此时发送事件，TUI 的 tool card 会渲染出 `<command>` / `<file>` 等字面量。

```rust
// ContentBlockStart 时：只记录，不发送事件
ContentBlockStart::ToolUse { id, name, input: _, caller } => {
    current_tool_indices.insert(event_index, tool_uses.len());
    tool_uses.push(ToolUseState { id, name, input_buffer: String::new(), ... });
}

// InputJsonDelta 时：增量拼接并尝试解析
Delta::InputJsonDelta { partial_json } => {
    tool_state.input_buffer.push_str(&partial_json);
    if let Some(value) = parse_tool_input(&tool_state.input_buffer) {
        tool_state.input = value;  // 每次增量后尝试更新解析结果
    }
}

// ContentBlockStop 时：最终解析并发送事件
StreamEvent::ContentBlockStop { index } => {
    let tool_state = tool_uses.get(tool_idx);
    // 最终解析
    if !tool_state.input_buffer.trim().is_empty() {
        tool_state.input = parse_tool_input(tool_state.input_buffer);
    }
    // 发送给 TUI（通过 tx_event channel）
    let _ = tx_event.send(Event::ToolCallStarted {
        id: tool_state.id,
        name: tool_state.name,
        input: final_tool_input(tool_state),
    }).await;
}
```

**`current_tool_indices` 的作用**：把 OpenAI 的 `tool_calls[].index`（这是 OpenAI API 给并行工具调用的内部序号）映射到 `tool_uses` 的本地索引。因为 OpenAI batch 模式下，所有 ContentBlockStart 先到，所有 ContentBlockDelta 后到，所有 ContentBlockStop 最后到，不维护映射就无法知道每个 Stop 对应哪个工具调用。

#### 6.1.3 工具路由层（`tool_routing.rs:19-704`）

收到 `ToolCallStarted` 和 `ToolCallComplete` 后，CodeWhale **不是**用一个通用组件显示所有工具，而是根据工具名路由到**专门的渲染器**：

```rust
fn handle_tool_call_started(app, tool_id, tool_name, input) {
    match tool_name.as_str() {
        // 文件探索组 → 合并在一个 ExploringCell
        "read_file" | "list_dir" | "grep_files" | "list_files"
            => ToolCell::Exploring(cell)

        // Shell 执行 → 专用 ExecCell
        "exec_shell" | "exec_shell_wait" | "exec_shell_interact" | ...
            => ToolCell::Exec(cell)

        // 计划更新 → PlanUpdateCell
        "update_plan" => ToolCell::PlanUpdate(cell)

        // Diff 预览
        "apply_patch" => ToolCell::PatchSummary(cell)

        // MCP 工具
        "mcp_*" => ToolCell::Mcp(cell)

        // Web 搜索
        "web_search" | "search*" => ToolCell::WebSearch(cell)

        // 默认
        _ => ToolCell::Generic(cell)
    }
    // 注册到 app.tool_cells、app.active_tool_details
}
```

#### 6.1.4 TUI 渲染层（`history.rs`）

**工具卡片的渲染结构**（每一种 Cell 类型都实现 `render()` 方法）：

```
╭ ◷ ◆ patch  running (12s) · src/main.rs ────────────
│ +  1  fn main() {
│ +  2      println!("hello");
│ +  3  }
│                               +3 lines
╰
```

渲染要素详解：

| 元素 | 来源 | 说明 |
|---|---|---|
| `◷` | `TOOL_RUNNING_SYMBOLS` (◷◶◵◴) | 每 720ms 轮换一帧的运行时微动效，完成后变 `✓` 或 `✗` |
| `◆` | `family_glyph()` (tool_card.rs) | 单字符动词标记：`▷` read, `◆` patch, `▶` run, `⌕` find, `◐` delegate, `⋮⋮` fanout, `•` generic |
| `patch` | `family_label()` | 动词标签 |
| `running` | `tool_status_label()` | 状态标签：running / done / issue |
| `(12s)` | elapsed time | 3 秒后才出现 |
| `· src/main.rs` | `tool_header_summary_for_name()` | 从 input 中提取最有信息量的字段（文件路径、命令名、搜索查询等） |

**输出渲染策略（`render_tool_output_mode`）**：
- **Live 模式**：`head(前 N 行) + tail(后 M 行)` + `"+N lines omitted; Alt+V for details"` 折叠提示
- **Transcript 模式**：展示全部输出
- **智能行选择**：预算内优先展示包含 ERROR、WARNING、文件路径的"重要"行

**流式文本渲染**（`streaming/` 目录）：

```
原始 delta → LineBuffer.push → take_committable → StreamChunker.push_delta → commit tick
```

- **双速策略**：Smooth 模式（每次 1 chunk）用于正常显示，CatchUp 模式（一次性清空）用于积压
- **低动态模式**：始终 Smooth，防止快速刷新造成眼睛疲劳
- **grapheme 对齐**：按完整字形切分，不会在 emoji / CJK 字符中间断

---

### 6.2 OpenCode — 协议抽象 → 统一事件 → TUI 组件

#### 6.2.1 协议层工具提取（`protocols/utils/tool-stream.ts`）

OpenCode 用一个**可复用、协议无关**的 `ToolStream` 模块统一处理所有提供商的工具调用流：

```ts
// 核心数据结构
interface PendingTool {
  id: string              // 最终工具调用 ID
  name: string            // 工具名
  input: string           // 累积的原始 JSON 字符串
  providerExecuted?: boolean  // 是否由提供商端执行（如 Anthropic web_search）
  providerMetadata?: any
}
```

**三个版本的 append 函数，适配不同协议的流式语法：**

```ts
// 1. OpenAI Chat — identity 可能在第一个 delta 才到
//    tool_calls[].index 是流式 key
ToolStream.appendOrStart(route, tools, key, {
  id: delta.id,           // 可能是 undefined
  name: delta.name,       // 可能是 undefined
  text: delta.arguments   // JSON 片段
})

// 2. Anthropic Messages — 先有 content_block_start，再有 content_block_delta
//    content_block.index 是流式 key
ToolStream.start(tools, key, { id, name })
// 随后
ToolStream.appendExisting(route, tools, key, delta.partial_json)

// 3. OpenAI Responses — final input 在 response.output_item.done
//    item_id 是流式 key
ToolStream.finishWithInput(route, tools, key, finalInput)
```

**`finishAll` — OpenAI Chat 专用的批量终结：**
```ts
// OpenAI 不在每个工具调用上发送 stop 事件，
// 而是整个 choice 收到 finish_reason 时统一触发
ToolStream.finishAll(route, tools)
  → 遍历所有 PendingTool
  → parseToolInput() 解析 JSON 字符串 → JS 对象
  → 为每个工具发出: toolInputEnd + toolCall({ id, name, input: parsedObj })
```

**JSON 错误处理**：`parseToolInput`（`shared.ts`）通过 `Schema.decodeUnknown` 解码，空输入当作 `{}` 处理。解析失败时产生 `InvalidProviderOutput` 错误（非致命，会被记录为 provider-error 事件）。

#### 6.2.2 统一事件定义（`schema/events.ts`）

所有协议层产出的工具事件收敛到 6 个统一事件类型：

```ts
// 生命周期:
tool-input-start  → { id, name, providerMetadata? }
tool-input-delta  → { id, name, text }          // 原始 JSON 字符串片段
tool-input-end    → { id, name, providerMetadata? }

// 执行阶段:
tool-call         → { id, name, input }          // input 已解析为对象
tool-result       → { id, name, result, output? }  // result: { type: "json"|"text", value }
tool-error        → { id, name, message, error? }
```

**事件过滤**：所有 `LLMEvent` 都有类型守卫 `LLMEvent.is.toolCall`, `LLMEvent.is.toolInputDelta` 等，可以在 Effect Stream 中直接 filter。

#### 6.2.3 会话处理器的工具状态机（`processor.ts:63-704`）

这是 OpenCode 最核心的工具调用状态管理。整个流转过程：

```
┌──────────────┐   ┌───────────────┐   ┌──────────────┐   ┌──────────────┐
│  tool-input  │ → │   tool-call   │ → │  tool-result │ → │ tool-error   │
│  -start      │   │               │   │  (success)   │   │  (failure)   │
│  -delta      │   │               │   │              │   │              │
│  -end        │   │               │   │              │   │              │
└──────┬───────┘   └───────┬───────┘   └──────┬───────┘   └──────┬───────┘
       │                   │                   │                   │
       ▼                   ▼                   ▼                   ▼
  ensureToolCall()   updateToolCall()   completeToolCall()   failToolCall()
       │                   │                   │                   │
       ▼                   ▼                   ▼                   ▼
  status: pending    status: running     status: completed    status: error
  input: {}          input: parsedObj    output: "..."        error: "..."
  raw: ""            time.start = now    time.end = now       time.end = now
```

**`ensureToolCall` 的幂等性**：多次调用同一个 toolCallID 只会创建一次 part：

```ts
const existing = yield* readToolCall(input.id)
if (existing) {
  // 如果已有 running 状态的 part，更新 providerExecuted 元数据
  if (!input.providerExecuted || existing.part.metadata?.providerExecuted) return existing
  // ... 更新现有 part
}
// 否则创建新的 ToolPart（status: "pending"）
```

**`inputEnded` 标记的作用**：如果 `tool-call` 事件早于 `tool-input-end` 到达，处理器会合成缺失的 end 事件，确保状态机不会卡住。

**Doom loop 检测**（processor.ts:513-540）：
```ts
// 取最近 3 个 tool parts
const recentParts = parts.slice(-3)
if (recentParts.every(p =>
    p.type === "tool" &&
    p.tool === value.name &&
    JSON.stringify(p.state.input) === JSON.stringify(input)
)) {
    yield* permission.ask({ permission: "doom_loop", ... })
}
```

#### 6.2.4 TUI 到事件系统的桥接（`sync-v2.tsx`）

事件从 Effect 层到 Solid.js TUI 的路径：

```
SessionEvent (event.ts)
  → EventV2.Service.publish() → SQLite + PubSub
    → EventV2Bridge (event-v2-bridge.ts) → GlobalBus.emit()
      → sync-v2.tsx (subscribe) → Solid store 更新
```

**工具调用的 store 更新（sync-v2.tsx:200-287）**：

```ts
// tool-input-started → 创建新 tool item
"session.next.tool.input.started" → {
    match.content.push({
        type: "tool",
        id: callID,
        name,
        state: { status: "pending", input: "" }
    })
}

// tool-input-delta → 增量追加（原始 JSON 文本）
"session.next.tool.input.delta" → {
    match.state.input += event.properties.delta  // 字符串拼接
}

// tool-call → 转为 running + 解析输入
"session.next.tool.called" → {
    match.state = {
        status: "running",
        input: event.properties.input,  // 现在是对象了
        structured: {},
        content: [],
    }
    match.time.ran = Date.now()
}

// tool-success → 转为 completed
"session.next.tool.success" → {
    match.state = { ...match.state, status: "completed", ... }
    match.time.completed = Date.now()
}

// tool-failed → 转为 error
"session.next.tool.failed" → {
    match.state = {
        status: "error",
        error: { type: "unknown", message: ... },
        input: running.input,
        ...
    }
}
```

#### 6.2.5 TUI 渲染层（`session/index.tsx`, `session-v2.tsx`）

**按工具名的组件分发**（`session/index.tsx:1658-1740`）：

```tsx
const PART_MAPPING = {
  tool: ToolPart,
  // ...
}

const ToolPart = (props) => {
  return (
    <Switch>
      <Match when={props.tool === "bash"}>
        <Shell ... />
      </Match>
      <Match when={props.tool === "read"}>
        <Read ... />
      </Match>
      <Match when={props.tool === "write"}>
        <Write ... />
      </Match>
      <Match when={props.tool === "edit"}>
        <Edit ... />
      </Match>
      <Match when={props.tool === "apply_patch"}>
        <ApplyPatch ... />
      </Match>
      <Match when={props.tool === "task"}>
        <Task ... />
      </Match>
      <Match when={props.tool === "todowrite"}>
        <TodoWrite ... />
      </Match>
      <Match when={props.tool === "question"}>
        <Question ... />
      </Match>
      {/* 默认 */}
      <Match when={true}>
        <GenericTool ... />
      </Match>
    </Switch>
  )
}
```

**两个视觉模式：**

1. **`InlineTool`** (L1788-1866) — 紧凑单行显示，用于工具执行中：
   ```
   ⏳ grep  Searching...     ← 带微动效 spinner
   ✓ grep  Found 12 matches ← 完成状态
   ✗ grep  Error: no files   ← 错误状态
   ```

2. **`BlockTool`** (L1964-2010) — 展开的带边框块，用于显示工具输出：
   ```
   ╭─ grep · Found 12 matches ──╮
   │ file1.ts:123: import ...   │
   │ file2.ts:456: import ...   │
   │                            │
   │ 12 lines                   │
   ╰────────────────────────────╯
   ```

---

### 6.3 DeepAgents — 源码分析：dcode 如何调用 SDK 实现 TUI Agent

本节基于 `deepagents` 仓库源码（`/home/user/agent_tree/reference/deepagents/`），分析 `deepagents-code`（即 `dcode`）如何使用 `deepagents` SDK 构建完整的 TUI 编码 agent。

#### 6.3.1 架构概览：三层架构

dcode 采用**三层架构**：

```
┌─────────────────────────────────────────────────────────────┐
│  TUI 层 (Textual)                                           │
│  DeepAgentsApp + TextualUIAdapter + widgets/                │
│  负责：渲染消息、工具调用卡片、HITL 审批、slash 命令           │
├─────────────────────────────────────────────────────────────┤
│  Agent 层 (deepagents SDK)                                  │
│  create_deep_agent() → create_agent() → LangGraph           │
│  负责：middleware 栈、tool 注册、stream、状态管理              │
├─────────────────────────────────────────────────────────────┤
│  传输层 (langgraph dev server)                               │
│  RemoteAgent + langgraph-sdk                                │
│  负责：HTTP+SSE 通信、checkpoint 持久化、MCP 管理             │
└─────────────────────────────────────────────────────────────┘
```

`server.py` 启动一个 `langgraph dev` 子进程，子进程中 `server_graph.py:make_graph()` 调用 `create_cli_agent()` 构建 agent graph。TUI 通过 `RemoteAgent`（封装 `langgraph-sdk` 的 `RemoteGraph`）与服务端通信，所有 streaming 走 HTTP+SSE。

#### 6.3.2 SDK 核心：`create_deep_agent()` 如何组装 Agent

核心文件：`libs/deepagents/deepagents/graph.py:236-866`

**入参结构**：

```python
def create_deep_agent(
    model: str | BaseChatModel | None = None,   # provider:model 字符串
    tools: Sequence[...] | None = None,          # 附加工具
    *,
    system_prompt: str | SystemMessage | None = None,
    middleware: Sequence[AgentMiddleware] = (),   # 用户中间件
    subagents: Sequence[SubAgent | CompiledSubAgent | AsyncSubAgent] | None = None,
    skills: list[str] | None = None,
    memory: list[str] | None = None,
    permissions: list[FilesystemPermission] | None = None,
    backend: BackendProtocol | BackendFactory | None = None,
    interrupt_on: dict[str, bool | InterruptOnConfig] | None = None,
    ...
) -> CompiledStateGraph
```

**九步组装流程**：

1. **模型解析** (`_models.resolve_model`)：处理 `"anthropic:claude-sonnet-4-6"` 或 `BaseChatModel` 实例
2. **Harness Profile 匹配** (`_harness_profile_for_model`)：根据模型名匹配预置 profile（含 system_prompt_suffix、tool_description_overrides、excluded_tools）
3. **工具加工** (`_apply_tool_description_overrides`)：用 profile 覆写工具描述
4. **子代理分离**：将 `SubAgent | CompiledSubAgent | AsyncSubAgent` 分类处理，自动添加 `general-purpose` 子代理
5. **Middleware 栈组装**（固定顺序）：

```python
middleware_stack = [
    TodoListMiddleware(),              # write_todos 工具
    SkillsMiddleware(...),             # 若 skills 参数非空
    FilesystemMiddleware(              # 核心：文件工具 + 权限
        backend=backend,
        permissions=permissions,
    ),
    SubAgentMiddleware(...),           # task 工具 + 子代理管理
    SummarizationMiddleware(...),      # 上下文压缩
    PatchToolCallsMiddleware(),        # 修复中断的工具调用
    AsyncSubAgentMiddleware(...),      # 若 async subagents 存在
    *user_middleware,                  # ← 用户传入的中间件插在这里
    *profile_extra_middleware,         # profile 的额外中间件
    _ToolExclusionMiddleware(...),     # 若 excluded_tools
    AnthropicPromptCachingMiddleware(),# 总是添加（非 Anthropic 则 no-op）
    MemoryMiddleware(...),             # 若 memory 参数非空
    HumanInTheLoopMiddleware(...),     # 若 interrupt_on 非空
]
```

6. **System prompt 组装**：`USER` → `BASE`（或 profile 的 `CUSTOM`） → `SUFFIX`
7. **State 定义**：`DeepAgentState(AgentState)` 使用 `DeltaChannel` 减少 checkpoint 大小
8. **Config**：`recursion_limit=9999`，metadata 标签
9. **调用** `create_agent(middleware=middleware_stack)` → 编译为 `CompiledStateGraph`

**不可排除的中间件**：

```python
_REQUIRED_MIDDLEWARE: tuple = (
    (FilesystemMiddleware, ()),
    (SubAgentMiddleware, ()),
)
```
这两个是深层代理必需的基础设施，profile 中的 `excluded_middleware` 无法移除它们。

#### 6.3.3 dcode 如何使用 `create_deep_agent`

核心文件：`libs/code/deepagents_code/agent.py:1-1464` 中的 `create_cli_agent()`

**cwd 层级的 middleware 封装**：dcode 在 SDK 的 `create_deep_agent` 之上再封装了一层：

```python
def create_cli_agent(
    ...,
    model: BaseChatModel,
    tools: Sequence[BaseTool],
    backend: BackendProtocol,
    ...
) -> Pregel:
    # 1. 构建 CompositeBackend（路由后端）
    backend = CompositeBackend(
        default=LocalShellBackend(root_dir=cwd, inherit_env=True),
        routes={
            "/large_tool_results/":     FilesystemBackend(virtual_mode),
            "/conversation_history/":   FilesystemBackend(virtual_mode),
        }
    )

    # 2. 自定义中间件栈（在 SDK middleware 之上）
    extra_middleware = [
        ConfigurableModelMiddleware(),          # 模型切换
        _FilesystemEmptyResultMiddleware(),     # 空结果处理
        ResumeStateMiddleware(),                # 上下文 token 持久化
        AskUserMiddleware(),                    # ask_user 工具
        MemoryMiddleware(...),                  # AGENTS.md 加载
        SkillsMiddleware(...),                  # 技能加载（builtin + user + project）
        CodeInterpreterMiddleware(...),         # JS REPL（若 --interpreter）
        LocalContextMiddleware(...),            # git info + 目录树
        ShellAllowListMiddleware(...),          # shell 白名单（非交互式模式）
        SummarizationToolMiddleware(),          # compact_conversation 工具
    ]

    # 3. HITL 中断配置
    interrupt_on = {
        "execute": ..., "write_file": ..., "edit_file": ...,
        "web_search": ..., "fetch_url": ..., "task": ...,
        "start_async_task": ...,
    }

    # 4. 加载文件系统子代理定义
    subagents = list_subagents(...)

    # 5. 调用 SDK 核心
    return create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=system_prompt,
        middleware=extra_middleware,
        subagents=subagents,
        skills=skills,
        memory=memory,
        permissions=permissions,
        backend=backend,
        interrupt_on=interrupt_on,
    )
```

**关键设计：`ShellAllowListMiddleware`**（agent.py:89-199）

这是一个自定义 middleware，继承 `AgentMiddleware` 并覆写 `wrap_tool_call`：

```python
class ShellAllowListMiddleware(AgentMiddleware):
    def __init__(self, allow_list: list[str]) -> None:
        self._allow_list = list(allow_list)

    def _validate_tool_call(self, request: ToolCallRequest) -> ToolMessage | None:
        if request.tool_call["name"] != "execute":
            return None  # 不是 execute 工具，放行
        command = request.tool_call.get("args", {}).get("command", "")
        if is_shell_command_allowed(command, self._allow_list):
            return None  # 命令在白名单中，放行
        # 直接返回错误 ToolMessage，不触发 HITL
        return ToolMessage(
            content=f"Shell command rejected: `{command}` is not in the allow-list.",
            tool_call_id=request.tool_call["id"],
            status="error",
        )

    def wrap_tool_call(self, request, handler):
        if (rejection := self._validate_tool_call(request)) is not None:
            return rejection   # 短路，不执行工具
        return handler(request)  # 正常执行
```

**为什么这样做**：返回 `ToolMessage(status="error")` 而不是抛出异常，可以让模型看到错误并尝试其他方法，而不是中断整个 agent 运行。避免了 HITL 中断/恢复循环导致 LangSmith trace 碎片化。

#### 6.3.4 流式数据如何从 Agent 到 TUI — `TextualUIAdapter`

核心文件：`libs/code/deepagents_code/textual_adapter.py:370-1551` 中的 `execute_task_textual()`

这是 dcode 最关键的函数，它实现了从 agent streaming 到 Textual 渲染的完整桥接。

**流式循环架构**：

```python
async def execute_task_textual(user_input, agent, ...):
    # 准备输入
    prompt_text, mentioned_files = await parse_file_mentions(user_input)
    # ↑ 解析 @file 引用并把内容嵌入到 prompt 中

    stream_input = {"messages": [{"role": "user", "content": message_content}]}

    while True:  # 外层循环：处理 HITL 中断后重入
        async for chunk in agent.astream(
            stream_input,
            stream_mode=["messages", "updates"],  # 两种模式
            subgraphs=True,
            config=config,
            durability="exit",
        ):
            namespace, current_stream_mode, data = chunk  # 3-元组

            if current_stream_mode == "updates":
                # 处理中断（HITL、ask_user）
                ...
            elif current_stream_mode == "messages":
                message, metadata = data  # 2-元组
                # 处理各种消息类型
                ...
```

**两种流模式**：

1. **`stream_mode="messages"`** — 流式内容输出。每个 chunk 是 `(message, metadata)` 对，message 是 LangChain 的 `AIMessageChunk`、`ToolMessage`、`HumanMessage` 等。`content_blocks` 属性包含细粒度块。

2. **`stream_mode="updates"`** — 状态更新。用于检测 `__interrupt__`（HITL）、`todos`（任务列表更新）等图状态变化。

**Namespace 过滤**（textual_adapter.py:548-556）：

```python
ns_key = tuple(namespace) if namespace else ()  # 哈希化
is_main_agent = ns_key == ()  # 空 namespace = 主 agent
# 子代理的 namespace 形如 ("task:call_xxx",)
# 只渲染主 agent 的输出
if not is_main_agent:
    continue
```

**工具调用的提取流程**（textual_adapter.py:845-970）：

这是核心的 tool call 提取代码，逐块说明：

**第一步：buffer 机制 — 解决流式片段到达乱序**

```python
# 全局 buffer：按 tool call 的 index/id 缓冲区
tool_call_buffers: dict[str | int, dict] = {}

for block in message.content_blocks:
    if block_type in {"tool_call_chunk", "tool_call"}:
        chunk_name = block.get("name")   # 工具名（可能缺失）
        chunk_args = block.get("args")   # 参数（可能是 str/dict/None）
        chunk_id   = block.get("id")     # 最终 tool call ID
        chunk_index = block.get("index") # 流式 index

        # 用 index 或 id 作为 buffer key
        buffer_key = chunk_index if chunk_index is not None else chunk_id

        buffer = tool_call_buffers.setdefault(buffer_key, {
            "name": None, "id": None,
            "args": None, "args_parts": [],
        })

        # 逐步积累 name/id
        if chunk_name: buffer["name"] = chunk_name
        if chunk_id:   buffer["id"] = chunk_id

        # 逐步积累 args（支持 str 拼接，也支持 dict 直接替换）
        if isinstance(chunk_args, dict):
            buffer["args"] = chunk_args
        elif isinstance(chunk_args, str):
            # JSON 片段增量拼接，去重
            parts = buffer["args_parts"]
            if not parts or chunk_args != parts[-1]:
                parts.append(chunk_args)
            buffer["args"] = "".join(parts)
```

**第二步：等待缓冲区就绪后才创建 TUI widget**

```python
        # 只有 name 和 args 都就绪后才渲染
        if buffer_name is None: continue

        parsed_args = buffer.get("args")
        if isinstance(parsed_args, str):
            # JSON 字符串 → 字典
            parsed_args = json.loads(parsed_args)
        elif parsed_args is None:
            continue

        if not isinstance(parsed_args, dict):
            parsed_args = {"value": parsed_args}
```

**第三步：创建 ToolCallMessage widget 并注册到追踪表**

```python
        if buffer_id is not None and buffer_id not in displayed_tool_ids:
            displayed_tool_ids.add(buffer_id)

            # 特殊工具保留 Thinking spinner
            keep_thinking = buffer_name in _TOOL_CALLS_KEEP_THINKING_SPINNER
            # ↑ frozenset({"edit_file"}) — 编辑工具的参数/审批阶段可能很长

            if not keep_thinking:
                await adapter._set_spinner(None)  # 隐藏全局 spinner

            # 创建工具调用消息 widget
            tool_msg = ToolCallMessage(buffer_name, parsed_args)
            await adapter._mount_message(tool_msg)

            # 注册到 current_tool_messages（用于后续匹配 ToolMessage）
            adapter._current_tool_messages[buffer_id] = tool_msg

            if keep_thinking:
                await adapter._set_spinner("Thinking")  # edit_file 保留 spinner
            else:
                tool_msg.set_running()  # 显示每工具微动效
```

**第四步：工具结果匹配 — ToolMessage 到达时更新 widget**

```python
        if isinstance(message, ToolMessage):
            tool_id = message.tool_call_id
            if tool_id and tool_id in adapter._current_tool_messages:
                tool_msg = adapter._current_tool_messages.pop(tool_id)

                if message.status == "success":
                    tool_msg.set_success(output_str)
                else:
                    tool_msg.set_error(output_str or "Error")

            # 文件操作展示 diff
            if file_op_record and file_op_record.diff:
                await adapter._mount_message(
                    DiffMessage(file_op_record.diff, display_path)
                )
```

**Spinner 管理策略**（textual_adapter.py:740-746）：

```python
# 只有当所有在途工具都完成后才恢复 Thinking spinner
if adapter._set_spinner and not adapter._current_tool_messages:
    await adapter._set_spinner("Thinking")
```

**异常安全网**（textual_adapter.py:291-306）：

```python
def finalize_pending_tools_with_error(self, error: str):
    """把所有未完成的工具标记为 error 并清理"""
    for tool_msg in list(self._current_tool_messages.values()):
        tool_msg.set_error(error)
    self._current_tool_messages.clear()
```

#### 6.3.5 TUI 渲染层 — `ToolCallMessage` widget

核心文件：`libs/code/deepagents_code/widgets/messages.py:673-1072`

**Widget 结构**：

```
┃ ◆ execute npm run build
┃   (cwd=/workspace)         ← 参数行（通过 _TOOLS_WITH_HEADER_INFO 控制）
┃   ◷ Running...             ← 状态行（微动效 spinner）
┃   ╎ Build output line 1   ← 输出预览（6 行 / 400 字符）
┃   ╎ Build output line 2
┃   Ctrl+O to expand (42 more lines)  ← 展开提示
```

**状态生命周期**（messages.py:792-793）：

```python
self._status = "pending"     # 等待审批 / auto-approve
# → set_running()  → "running"  (启动微动效 spinner)
# → set_success()  → "success"  (显示绿色 ✓)
# → set_error()    → "error"    (显示红色 ✗)
# → pause_running() → 暂停微动效（HITL 等待时）
```

**微动效实现**（messages.py:920-960）：

```python
# 每 200ms 轮换一帧
_frames = ["◷", "◶", "◵", "◴"]
def _advance_spinner(self):
    self._spinner_position = (self._spinner_position + 1) % len(self._frames)
    self._status_widget.update(self._frames[self._spinner_position])
```

**输出折叠逻辑**（messages.py:1030-1072）：

```python
# Ctrl+O 切换 expanded/collapsed
# collapsed：显示前 PREVIEW_LINES(6) 行，截断 PREVIEW_CHARS(400)
# expanded：显示完整输出
```

**工具显示格式化**（`tool_display.py` 中的 `format_tool_display`）：

```python
# 不同工具用不同的显示格式：
# task → "⚙ task  Research the topic"   (带 description)
# execute → "▶ execute  npm run build"   (带 command)
# read_file → "▷ read_file  /src/main.py" (带路径)
# write_file → "✎ write_file  /src/new.py" (带路径)
# edit_file → "◆ edit_file  /src/main.py" (带路径)
# grep → "⌕ grep  pattern in /src/"      (带搜索信息)
# glob → "☍ glob  **/*.py"               (带模式)
# 其他 → "• tool_name  key=val, key=val"  (通用格式)
```

**HITL 审批组件**（`widgets/tool_widgets.py`）：

为不同工具提供专用的审批确认界面：

| 工具 | Widget | 显示内容 |
|---|---|---|
| `write_file` | `WriteFileApprovalWidget` | 完整文件内容 + 语法高亮 |
| `edit_file` | `EditFileApprovalWidget` | 彩色 unified diff |
| `execute` | `ExecuteApprovalWidget` | 命令预览 + 工作目录 |
| 默认 | `GenericApprovalWidget` | 所有参数的 key-value 列表 |

#### 6.3.6 服务端/客户端分离架构

**服务端**（`server_graph.py:243`）：

```python
def make_graph():
    config = ServerConfig.from_env()
    model = create_model(config)
    tools = [fetch_url, web_search]  # + MCP tools
    # 创建 sandbox（如需要）
    return create_cli_agent(model=model, tools=tools, ...)

# 模块级导出，供 langgraph dev 服务发现
graph = make_graph()
```

**客户端**（`remote_client.py` 中的 `RemoteAgent`）：

```python
class RemoteAgent:
    """封装 langgraph.pregel.remote.RemoteGraph"""
    async def astream(self, input, *, stream_mode, subgraphs, config, ...):
        async for event in self._graph.astream(...):
            # 将 SSELoop 的 raw dict → LangChain message 对象
            yield event
```

**LangGraph Server 的子进程管理**（`server.py:558`）：

```python
class ServerProcess:
    """管理 langgraph dev 子进程生命周期"""
    async def start(self):
        # 1. 生成 langgraph.json 配置
        # 2. 启动 langgraph dev 子进程
        # 3. 轮询 /ok 端点直到健康
        # 4. 若默认端口被占用，自动 fallback
```

#### 6.3.7 dcode 的工具调用完整生命周期图

```
1. 用户输入 → agent.astream(stream_mode=["messages", "updates"])
                    ↓
2. LangGraph models node 调用 LLM → AIMessageChunk 流
                    ↓
3. content_blocks 中检测到 tool_call_chunk
   → TextualUIAdapter 用 buffer 机制积累 id/name/args
   → 当 args 解析为完整 JSON 对象时
   → 创建 ToolCallMessage widget (status="pending")
   → 注册到 _current_tool_messages[tool_id]
   → 调用 file_op_tracker.start_operation()
                    ↓
4. 根据 interrupt_on 配置：
   ├── 不需要审批：自动执行
   │   → set_running() 启动微动效
   │   → 执行工具
   │   → ToolMessage(status="success") 到达
   │   → tool_msg.set_success(output)
   │   → 若有文件 diff → 渲染 DiffMessage
   │
   └── 需要审批：触发 HITL
       → pause_running() 暂停微动效
       → 弹出 ApprovalWidget (如 EditFileApprovalWidget)
       → 用户选择 Approve / Reject / Edit
       → approve → 返回 Command(resume=approved_result)
       → reject  → 返回 Command(resume=rejected_result)
       → 重置 spinner → "Thinking"
                    ↓
5. 所有在途工具完成后
   → adapter._current_tool_messages 为空
   → 恢复 spinner → "Thinking"
   → 下一个 agent turn...
                    ↓
6. 异常安全网：
   → finalize_pending_tools_with_error()
   → 把所有未完成的 tool widget 标记为 error
```

---

### 6.4 三框架工具调用处理的核心设计哲学对比

| 维度 | CodeWhale | OpenCode | DeepAgents (dcode) |
|---|---|---|---|
| **解析层级** | 单层：`parse_sse_chunk` 直接产出 `StreamEvent` | 两层：协议 `step()` → `LLMEvent` → 处理器 | 三层：ChatModel → `content_blocks` → `buffer` → `ToolCallMessage` |
| **流式参数处理** | `InputJsonDelta` 增量追加到 `input_buffer` → 最终 `serde_json` 解析 | `tool-input-delta` 追加 `raw` 字段 → `ToolStream.finishAll()` | `tool_call_chunk.args`（str/dict 混合）→ buffer `args_parts` 去重拼接 → `json.loads()` |
| **buffer 设计** | `HashMap<u32, u32>` (tool index → content index) | `ToolStream.State<K>` (泛型 StreamingKey → PendingTool) | `dict[str\|int, dict]` (buffer_key → {name, id, args, args_parts}) |
| **工具调用触发时机** | `ContentBlockStop` (延迟到输入完成) | `tool-call` 事件 (ToolStream finish 后) | `args` 解析为完整 dict 后立即创建 widget (不等 MessageStop) |
| **工具名分发** | `match tool_name` → 专用 Cell 类型 (10 种) | `Switch(tool)` → 专用组件 (12+ 种) | `format_tool_display()` 格式化 + `_TOOLS_WITH_HEADER_INFO` 过滤参数 + `_TOOL_CALLS_KEEP_THINKING_SPINNER` 控制 spinner |
| **状态管理** | `ToolUseState { input_buffer, ... }` | `ToolCall { raw, inputEnded, done: Deferred }` | `ToolCallMessage._status` (pending/running/success/error) + `_current_tool_messages` dict |
| **结果匹配** | `ToolCallComplete { id, result }` 通过 channel 回调 | `ToolMessage.tool_call_id` → `_current_tool_messages.pop(id)` | `ToolMessage.tool_call_id` → `_current_tool_messages.pop(id)` → `set_success/set_error` |
| **审批机制** | `EngineHandle::approve_tool_call()` 通过 channel 通信 | 权限服务 `permission.ask()` | LangGraph `__interrupt__` + `Command(resume=...)` + 专用 ApprovalWidget |
| **微动效** | `TOOL_RUNNING_SYMBOLS` (◷◶◵◴) 每 720ms 轮换 | 无明显微动效 (依赖 V2 event 系统更新) | `_frames` (◷◶◵◴) 每 200ms 轮换 + `pause_running()` 暂停 |
| **TUI 框架** | Rust ratatui (box-drawing 原生渲染) | React/Solid (InlineTool + BlockTool) | Python Textual (border-left + Content + CSS 样式) |
| **子代理工具** | 通过 `subagent_manager` 创建独立 engine | V2 event system + subgraph projection | LangGraph `subgraphs=True` + namespace 过滤 (ns_key == ()) |
| **异常安全网** | `loop_guard` + `context_recovery_attempts` | `deferred` + timeout + interrupted 清理 | `finalize_pending_tools_with_error()` 批量标记所有待处理工具 |

---

## 6. 选择建议

| 场景 | 推荐框架 |
|---|---|
| 快速原型、多工具协作、需要立即跑起来 | **DeepAgents (dcode 作为参考实现)** |
| 需要精确控制多协议、高性能、统一事件流 | **OpenCode (@opencode-ai/llm)** |
| 终极控制、Native 二进制/嵌入式/CLI 场景 | **CodeWhale** |
| 已在使用 LangChain/LangSmith 生态 | **DeepAgents** |
| 需要自建 Agent 框架并借鉴底层 SSE 解析 | **参考 CodeWhale 和 OpenCode 的实现** |
| 需要自建 Agent 框架并借鉴 middleware 架构 | **参考 dcode 的 agent.py 和 textual_adapter.py** |

---

---

## 7. 推理/思考块的处理 — 三框架对比

本节专门分析模型返回的 **推理/思考内容**（如 DeepSeek-R1 的 `reasoning_content`、Claude 的 `thinking` blocks、Gemini 的 `thought`）在三个框架中如何被识别、流转和渲染。

### 7.1 CodeWhale — `reasoning_content` 的全链路处理

#### 7.1.1 判断是否为推理模型

核心文件 `chat.rs:1947-2005`，三段判断：

```rust
// 第一段：模型名匹配（全局有效，不论 provider）
fn requires_reasoning_content(model: &str) -> bool {
    let lower = model.to_lowercase();
    lower.contains("deepseek-v4")          // V4 家族
        || lower.starts_with("deepseek-chat")
        || lower.starts_with("deepseek-reasoner")
        || lower.contains("reasoner")
        || lower.contains("-reasoning")
        || lower.contains("-thinking")
        || has_deepseek_r_series_marker(&lower)
}

// 第二段：提供商是否接受/返回 reasoning_content 字段
fn provider_accepts_reasoning_content(provider: ApiProvider) -> bool {
    matches!(provider,
        Deepseek | DeepseekCN | NvidiaNim | Openrouter
        | XiaomiMimo | Novita | Fireworks | Siliconflow | Arcee | Sglang
    )
}

// 第三段：联合判断 — 是否按思考块渲染流式内容
// (而非将其当作普通文本内联)
fn is_reasoning_model_for_stream(provider, model) -> bool {
    if requires_reasoning_content(model) { return true }
    provider_accepts_reasoning_content(provider) && model_supports_reasoning(model)
}
```

**关键设计**：`requires_reasoning_content` 只在模型名上判断，不依赖 provider。这允许 DeepSeek-V4 通过 generic `openai` provider 使用时仍然正确处理推理内容。

#### 7.1.2 SSE 解析中的思考内容提取

`chat.rs:2278-2301`，在 `parse_sse_chunk()` 函数中：

```rust
// 从 delta 中提取推理字段（支持 reasoning_content 和 reasoning）
let reasoning_text = reasoning_field(delta);  // reasoning_content || reasoning
let content_text = delta.get("content").as_str();

// ===== 情况 1：推理模型 + 有推理内容 =====
if is_reasoning_model && let Some(reasoning) = reasoning_text {
    if !*thinking_started {
        emit ContentBlockStart{Thinking { thinking: "" }};  // Open thinking block
        *thinking_started = true;
    }
    emit ContentBlockDelta{Delta::ThinkingDelta { thinking }};  // Streaming delta
}

// ===== 情况 2：非推理模型 + 有推理内容 + 无普通内容 =====
// 某些通用 OpenAI 代理把答案文本放在 reasoning_content 中
// 这种情况下将其当作普通文本渲染
let effective_content = match content_text {
    Some(content) => Some(content),
    None if !is_reasoning_model => reasoning_text,  // 内联为普通文本
    None => None,
};
```

**块间转换**：当推理结束、文本/工具开始时，需要发出 `ContentBlockStop` 关闭当前 thinking block：

```rust
// 文本出现时：关闭 thinking → 打开 text
if content && *thinking_started {
    emit ContentBlockStop{index: content_index};
    content_index += 1;
    *thinking_started = false;
}

// 工具调用出现时：关闭 thinking → 打开 tool
if tool_calls && *thinking_started {
    emit ContentBlockStop{index: content_index};
    content_index += 1;
    *thinking_started = false;
}
```

#### 7.1.3 reasoning_content 的请求端重放

DeepSeek 推理模式要求**后续轮的 assistant tool-call 消息必须携带 `reasoning_content`**，否则返回 HTTP 400。这涉及两处处理：

**构建消息时**（`chat.rs:1456-1498`）：

```rust
// build_chat_messages_with_reasoning() 中
let reasoning_content = thinking_parts.join("\n");
let has_reasoning = include_reasoning && !reasoning_content.is_empty();

if has_reasoning {
    msg["reasoning_content"] = json!(reasoning_content);
}
```

**最终安全网**（`chat.rs:1759-1807`）— `sanitize_thinking_mode_messages()`：

```rust
// 遍历所有 assistant 消息
for msg in messages {
    if role == "assistant" && has_tool_calls {
        if !msg.has("reasoning_content") {
            msg["reasoning_content"] = json!("(reasoning omitted)");
            substitutions += 1;
        }
    }
}
// 记录重放的 reasoning_content 总大小
// 以便用户了解有多少输入预算花在了先前推理痕迹上
```

#### 7.1.4 TUI 中的推理渲染

`history.rs:2147-2282` — `render_thinking()` 函数：

**视觉结构**：
```
┌─ Header ───────────────────────────────
│ … thinking live · 3.2s          ← opener + 标签 + 状态 + 耗时
├─ Body (italic, 12% warm tint) ──────────
│ ╎ First line of reasoning       ← rail + 内容
│ ╎ Second line                   ← 最后一行后有 ▎ 光标（流式时）
│ ╎ ▎                             ← 空内容但流式中显示 thinking...
├─ Affordance ────────────────────────────
│ ╎ More reasoning in Ctrl+O      ← 流式时
│ ╎ Space to expand · Full reasoning in Ctrl+O  ← 完成时
```

**视觉状态枚举**（`ThinkingVisualState`）：

```rust
enum ThinkingVisualState { Live, Done, Idle }
// Live   → 亮色 accent (ACCENT_REASONING_LIVE)
// Done   → 暗色 (TEXT_DIM)  
// Idle   → 暗色 (TEXT_DIM)
```

**行数限制策略**：
| 模式 | 限制 |
|---|---|
| 流式 (streaming) | 8 行，cut head（保留最新行，跟踪光标） |
| 已完成无摘要 (collapsed without summary) | 6 行，cut tail |
| 已完成有摘要 (summary) | 4 行 |

**渲染常量**：
```rust
const REASONING_OPENER: &str = "…";     // …
const REASONING_RAIL: &str = "╎ ";      // ╎ + space
const REASONING_CURSOR: &str = "▎";     // ▎
```

#### 7.1.5 流式推理管理模块

`streaming_thinking.rs` — 完整生命周期管理：

```rust
// 1. 第一个 delta 到达 → 创建流式 thinking entry
ensure_active_entry(app) → app.active_cell.push_thinking(HistoryCell::Thinking { ... })

// 2. 每个 delta → 追加文本
append(app, entry_idx, text) → content.push_str(text)

// 3. 推理结束 → 停止 spinner，记录耗时
finalize_active_entry(app, duration, remaining)
    → streaming = false
    → duration_secs = Some(elapsed)

// 4. 推理缓冲转储（用于 compaction 后保留摘要）
stash_reasoning_buffer_into_last_reasoning(app)
    → app.last_reasoning 保留推理内容

// 5. 翻译占位符（国际化支持）
translation_placeholder_frame(app)
    → "翻译中… (3.2s /)" 带微动效（|/-\）
replace_pending_translation(app, placeholder, translated)
    → 用翻译结果替换占位符
```

**P2.3 设计原则**：推理块 + 后续的工具调用共享同一个 `active_cell`，作为一个逻辑的 "Working…" 块展示。当文本开始输出时，才将 active_cell 的内容刷新到 history 中。

---

### 7.2 OpenCode — 跨协议的推理事件统一

#### 7.2.1 协议层 — 三协议的不同 thinking 格式统一化为 `LLMEvent`

OpenCode 的关键设计是将所有提供商的推理格式统一为 `reasoning-start / reasoning-delta / reasoning-end` 事件：

**OpenAI Chat**（`openai-chat.ts:349-350`）：
```
delta.reasoning_content → Lifecycle.reasoningDelta(state, events, "reasoning-0", delta.reasoning_content)
```
OpenAI Chat 只有一个隐式 content block，ID 固定为 `"reasoning-0"`。

**Anthropic Messages**（`anthropic-messages.ts:677-718`）：
```
content_block_start  { type: "thinking", thinking: "..." } → reasoningDelta("reasoning-{index}")
content_block_delta  { type: "thinking_delta", thinking: "..." } → reasoningDelta("reasoning-{index}")
content_block_delta  { type: "signature_delta", signature: "..." }
    → reasoningEnd("reasoning-{index}", providerMetadata: { signature })
```
Anthropic 的 `thinking` blocks 有独立的 `signature_delta`，用于验证推理内容的完整性。signature 被编码到 `providerMetadata` 中，后续轮次回传。

请求端 lowering（`anthropic-messages.ts:448-453`）：
```ts
if (part.type === "reasoning") {
    content.push({
        type: "thinking",
        thinking: part.text,
        signature: part.encrypted ?? signatureFromMetadata(part.providerMetadata),
    })
}
```

**Gemini**（`gemini.ts:382-410`）：
```
part { thought: true, text: "..." }
    → reasoningDelta("reasoning-0", text, metadata: { thoughtSignature })

part { thoughtSignature: "..." }
    → 记录的签名用于验证
```

Thought 和 Text 在 Gemini 中可以在同一个 content.parts 数组中交替出现。解析器维护 `reasoningSignature` 状态，在 `thought` 和普通 `text` 切换时自动发送 `reasoningEnd/reasoningStart`。

#### 7.2.2 AI SDK 桥接层

`ai-sdk.ts:158-188`：
```ts
case "reasoning-start":
    → LLMEvent.reasoningStart({ id: currentReasoningID, providerMetadata })
case "reasoning-delta":
    → LLMEvent.reasoningDelta({ id, text, providerMetadata })
case "reasoning-end":
    → LLMEvent.reasoningEnd({ id, providerMetadata })
```

用 `currentReasoningID` 管理隐式块的 ID 生成。

#### 7.2.3 会话处理器中的推理状态

`processor.ts:87,367-416`：

```ts
// 状态定义
reasoningMap: Record<string, ReasoningPart>

// reasoning-start → 创建 ReasoningPart
case "reasoning-start":
    ctx.reasoningMap[value.id] = {
        id, messageID, sessionID, type: "reasoning",
        text: "", time: { start: Date.now() },
        metadata: value.providerMetadata,
    }

// reasoning-delta → 增量追加文本
case "reasoning-delta":
    ctx.reasoningMap[value.id].text += value.text
    // V2: publish SessionEvent.Reasoning.Delta (ephemeral)

// reasoning-end → 完成推理块
case "reasoning-end":
    ctx.reasoningMap[value.id].metadata = value.providerMetadata
    finishReasoning(value.id)
    // V2: publish SessionEvent.Reasoning.Ended (durable)
```

**关键安全处理**：
- `reasoning-start` 重复 → 跳过（不创建重复 part）：`if (value.id in ctx.reasoningMap) return`
- `reasoning-delta` 无前置 start → 静默丢弃（orphan delta）：`if (!(value.id in ctx.reasoningMap)) return`
- `step-finish` 后未关闭的推理 → 在 cleanup 中自动关闭

**清理逻辑**（processor.ts:860-867）：
```ts
// 流结束时关闭所有未完结的推理
for (const part of Object.values(ctx.reasoningMap)) {
    part.time = { ...part.time, end: Date.now() }
    yield* session.updatePart(part)
}
ctx.reasoningMap = {}
```

#### 7.2.4 TUI 中的推理显示

**ThinkingMode 切换**（`thinking.ts`）：
```ts
// 用户可切换 show/hide 模式
const [thinkingMode, setThinkingMode] = useThinkingMode()
// 默认 hide（折叠推理），legacy 用户保留之前的设置
// OpenAI Responses API 的推理摘要解析：
function reasoningSummary(text: string) {
    // 解析 "**Inspecting PR workflow**\n\n<body>" 格式
    // 返回 { title, body } 用于独立渲染 header
}
```

**V2 渲染**（`sync-v2.tsx` 和 `session-v2.tsx`）：
- `part.type === "reasoning"` → `AssistantReasoning` 组件
- 折叠模式下显示摘要行，展开模式下显示完整内容
- 流式 reasoning delta 通过 ephemeral 事件到达但不持久化

---

### 7.3 DeepAgents (dcode) — Thinking 的当前处理状态

#### 7.3.1 当前状态：不渲染 Thinking 块

dcode 的 `textual_adapter.py:801-845` 中的 `content_blocks` 处理只处理两种 block type：

```python
for block in message.content_blocks:
    block_type = block.get("type")
    if block_type == "text":
        # 文本处理
    elif block_type in {"tool_call_chunk", "tool_call"}:
        # 工具调用处理
    # 其他类型（包括 "thinking"）被静默忽略
```

**这意味着 Anthropic/Claude 的 thinking blocks 不会被 dcode TUI 渲染。**

#### 7.3.2 Thinking 信息在底层仍被使用

虽然不渲染，但 thinking blocks 仍然：

1. **被 LangChain ChatAnthropic 内部处理**：ChatAnthropic 接收 SSE 流中的 `thinking_delta` 和 `signature_delta` 事件，管理签名验证
2. **签名被持久化到 checkpoint**：thinking 内容作为 AIMessage.content_blocks 的元素存储，signature 用于后续轮次的完整性验证
3. **Token 计数包含 thinking tokens**：`usage_metadata.output_tokens` 包含 thinking tokens（Anthropic 不单独报告 thinking token 数）

#### 7.3.3 非交互模式

`non_interactive.py:391-427` 同样只处理 `text` 和 `tool_call_chunk`/`tool_call`：

```python
for block in message_obj.content_blocks:
    block_type = block.get("type")
    if block_type == "text":
        # 文本输出
    elif block_type in {"tool_call_chunk", "tool_call"}:
        # 工具调用（显示名称和参数）
```

#### 7.3.4 Thinking 相关的 "spinner" 概念

dcode 中 `keep_thinking_spinner` 的概念与 LLM 推理无关，而是指：

```python
_TOOL_CALLS_KEEP_THINKING_SPINNER = frozenset({"edit_file"})
```

这控制了 `edit_file` 工具调用期间是否保留全局 "Thinking" spinner，因为 `edit_file` 的参数传输和 HITL 审批阶段可能很长，需要视觉反馈。

#### 7.3.5 为什么 dcode 不渲染 Thinking

这是**设计选择**而非实现遗漏，原因可能包括：

1. **Thinking 块对用户价值有限**：Claude 的 thinking 是模型内部的中间推理，通常只对调试有用
2. **上下文消耗**：渲染大量 thinking 文本会消耗 TUI 空间和渲染性能
3. **LangChain 框架层的抽象**：thinking signature 验证等已由 ChatAnthropic 内部处理，dcode 不需要关心
4. **与 OpenAI / Gemini 的一致性**：不同提供商的 thinking 格式差异大，统一渲染需要额外的协议适配工作

**如果要在 dcode 中添加 Thinking 渲染**，需要在 `textual_adapter.py` 的 content_blocks 循环中添加：

```python
elif block_type == "thinking":
    thinking_text = block.get("thinking", "")
    if thinking_text and is_main_agent:
        # 创建专门的 ThinkingMessage widget
        # 或使用现有的 AssistantMessage 加特殊样式
```

---

### 7.4 三框架 Thinking 处理对比表

| 维度 | CodeWhale | OpenCode | DeepAgents (dcode) |
|---|---|---|---|
| **支持哪些模型的 Thinking** | DeepSeek-V4 家族 (reasoning_content), 通用 (reasoning) | OpenAI (reasoning_content), Anthropic (thinking), Gemini (thought) | 继承 LangChain ChatModel 的支持 |
| **SSE 层的识别方式** | `reasoning_content` / `reasoning` 字段，按 provider 路由 | 协议特定的 delta 类型 (Anthropic: thinking_delta → reasoningDelta) | ChatModel 内部处理 |
| **统一事件格式** | `ContentBlockStart{Thinking}` + `Delta::ThinkingDelta` | `reasoning-start/delta/end` LLMEvent | 不转换，ChatModel 直接产 AIMessageChunk.content_blocks |
| **TUI 渲染** | `render_thinking()` — 完整可视化（header + rail + cursor + affordance） | `AssistantReasoning` 组件 + ThinkingMode 切换 | **不渲染**（block type "thinking" 被忽略） |
| **折叠模式** | 3 级折叠：流式 8 行 / 完成无摘要 6 行 / 有摘要 4 行 | show / hide 二态切换 | N/A |
| **签名验证** | N/A（DeepSeek 不支持签名） | Anthropic: signature_delta → providerMetadata 存储和回传 | ChatAnthropic 内部处理 |
| **请求端重放** | 需要（DeepSeek 400 错误要求），自动 sanitize + placeholder | 需要签名回传（Anthropic 完整性验证） | 自动（ChatAnthropic 内部） |
| **微动效** | `… thinking live · 3.2s` + `▎` 光标 | 无明显动效 | N/A |
| **国际化** | 翻译占位符 `translate_placeholder` + `replace_pending_translation` | 无 | N/A |

---

## 8. 关键源码索引

### CodeWhale
| 文件 | 行数 | 内容 |
|---|---|---|
| `crates/tui/src/client/chat.rs` | 3752 | SSE 解析 (`parse_sse_chunk`), `ContentBlockStart/Delta/Stop` 状态机 |
| `crates/tui/src/core/engine/turn_loop.rs` | 2756 | 主 turn loop, `ToolUseState` buffer, `ToolCallStarted` 延迟发送 |
| `crates/tui/src/core/events.rs` | 331 | `Event::ToolCallStarted/Complete` 事件定义 |
| `crates/tui/src/tui/tool_routing.rs` | 704 | `handle_tool_call_started/complete` 工具路由 |
| `crates/tui/src/tui/history.rs` | 4000+ | `ToolCell` 枚举, render, `GenericToolCell`, `render_tool_header_with_family_and_summary` |
| `crates/tui/src/tui/widgets/tool_card.rs` | - | `ToolFamily`, `family_glyph()`, `family_label()` |
| `crates/tui/src/tui/streaming/` | - | `LineBuffer`, `StreamChunker`, `AdaptiveChunkingPolicy` |

### OpenCode
| 文件 | 行数 | 内容 |
|---|---|---|
| `packages/llm/src/protocols/utils/tool-stream.ts` | 218 | `ToolStream` 通用工具累积器 |
| `packages/llm/src/protocols/utils/lifecycle.ts` | 102 | `Lifecycle` 文本/推理生命周期 |
| `packages/llm/src/protocols/openai-chat.ts` | 431 | OpenAI Chat protocol + step state machine |
| `packages/llm/src/schema/events.ts` | 370 | `LLMEvent` 完整定义 |
| `packages/opencode/src/session/processor.ts` | 1043 | `handleEvent` switch, `ensureToolCall`, doom loop 检测 |
| `packages/opencode/src/cli/cmd/tui/context/sync-v2.tsx` | - | V2 event → Solid store, pending/running/completed/error 转换 |
| `packages/opencode/src/cli/cmd/tui/routes/session/index.tsx` | - | `ToolPart`, `InlineTool`, `BlockTool` 组件 |

### DeepAgents (dcode)
| 文件 | 行数 | 内容 |
|---|---|---|
| `libs/deepagents/deepagents/graph.py` | 866 | `create_deep_agent()` SDK 核心 |
| `libs/code/deepagents_code/agent.py` | 1464 | `create_cli_agent()` dcode 二级封装, `ShellAllowListMiddleware` |
| `libs/code/deepagents_code/textual_adapter.py` | 1551 | `execute_task_textual()` 流式桥接, buffer 机制, HITL 处理 |
| `libs/code/deepagents_code/widgets/messages.py` | 2288 | `ToolCallMessage` widget, 状态驱动渲染, 微动效 |
| `libs/code/deepagents_code/widgets/tool_widgets.py` | 274 | HITL 审批组件 (WriteFile/EditFile/Execute/Generic) |
| `libs/code/deepagents_code/tool_display.py` | - | `format_tool_display()` 工具显示格式化 |
| `libs/code/deepagents_code/remote_client.py` | - | `RemoteAgent` 封装 langgraph-sdk |
| `libs/code/deepagents_code/server_graph.py` | 243 | `make_graph()` 服务端入口 |
| `libs/code/deepagents_code/server.py` | 558 | `ServerProcess` 管理 langgraph dev 子进程 |
