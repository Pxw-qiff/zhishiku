# LangChain4j 对话记忆管理

**摘要**：ChatMemory 管理多轮对话历史，支持按消息数或 Token 数窗口控制、多用户隔离、持久化存储。
**标签**：#LangChain4j #ChatMemory #对话记忆 #多轮对话 #持久化
**创建日期**：2026-05-08
**最后更新**：2026-05-08
**来源**：https://docs.langchain4j.dev

---

## 为什么需要对话记忆

LLM 本身是无状态的——每次请求都是独立的。要实现多轮对话（上下文理解），需要将历史消息随请求一起发送。ChatMemory 就是管理这些历史消息的组件。

```
无记忆：
  用户："我叫张三"  → AI："你好张三"
  用户："我叫什么？" → AI："我不知道你叫什么"  ✗

有记忆：
  用户："我叫张三"  → AI："你好张三"
  用户："我叫什么？" → AI："你叫张三"  ✓
```

## ChatMemory 接口

```java
public interface ChatMemory {
    Object id();
    void add(ChatMessage message);
    List<ChatMessage> messages();
    void clear();
}
```

LangChain4j 提供两种内置实现。

## MessageWindowChatMemory

按**消息条数**限制窗口大小。超出时丢弃最早的消息。

```java
ChatMemory memory = MessageWindowChatMemory.builder()
        .id("user-1")
        .maxMessages(20)   // 保留最近 20 条消息
        .build();
```

适用场景：简单对话，消息长度相对均匀。

## TokenWindowChatMemory

按**Token 数**限制窗口大小。需要配合 Tokenizer 使用。

```java
ChatMemory memory = TokenWindowChatMemory.builder()
        .id("user-1")
        .maxTokens(4000)   // 保留最近 4000 个 token
        .tokenizer(new OpenAiTokenizer("gpt-4o"))
        .build();
```

适用场景：消息长度差异大（如含代码），需要精确控制 Token 预算。

## 与 AI Service 集成

### 单用户（共享记忆）

```java
Assistant assistant = AiServices.builder(Assistant.class)
        .chatLanguageModel(model)
        .chatMemory(MessageWindowChatMemory.withMaxMessages(20))
        .build();
```

所有调用共享同一个记忆实例，适合单用户场景或后台任务。

### 多用户（隔离记忆）

```java
public interface Assistant {
    String chat(@MemoryId String userId, @UserMessage String message);
}

Assistant assistant = AiServices.builder(Assistant.class)
        .chatLanguageModel(model)
        .chatMemoryProvider(memoryId ->
            MessageWindowChatMemory.builder()
                .id(memoryId)
                .maxMessages(20)
                .build())
        .build();
```

每个 `userId` 拥有独立的对话历史：

```java
assistant.chat("alice", "我在做前端开发");
assistant.chat("bob",   "我在做数据分析");
assistant.chat("alice", "我在做什么？");  // → "你在做前端开发"
assistant.chat("bob",   "我在做什么？");  // → "你在做数据分析"
```

## 消息类型

ChatMemory 中存储的消息类型：

| 类型 | 说明 |
|------|------|
| `SystemMessage` | 系统提示（@SystemMessage 生成） |
| `UserMessage` | 用户消息 |
| `AiMessage` | AI 回复 |
| `ToolExecutionResultMessage` | 工具执行结果 |

窗口淘汰时，`SystemMessage` 默认不会被丢弃（始终保留）。

## 持久化存储

默认的 ChatMemory 存储在内存中，服务重启后丢失。要持久化，需实现 `ChatMemoryStore` 接口：

```java
public interface ChatMemoryStore {
    List<ChatMessage> getMessages(Object memoryId);
    void updateMessages(Object memoryId, List<ChatMessage> messages);
    void deleteMessages(Object memoryId);
}
```

### Redis 实现示例

```java
@Component
public class RedisChatMemoryStore implements ChatMemoryStore {

    @Autowired
    private StringRedisTemplate redis;

    private final ObjectMapper mapper = new ObjectMapper();

    @Override
    public List<ChatMessage> getMessages(Object memoryId) {
        String json = redis.opsForValue().get("chat:" + memoryId);
        if (json == null) return new ArrayList<>();
        return ChatMessageDeserializer.messagesFromJson(json);
    }

    @Override
    public void updateMessages(Object memoryId, List<ChatMessage> messages) {
        String json = ChatMessageSerializer.messagesToJson(messages);
        redis.opsForValue().set("chat:" + memoryId, json, Duration.ofHours(24));
    }

    @Override
    public void deleteMessages(Object memoryId) {
        redis.delete("chat:" + memoryId);
    }
}
```

### 数据库实现示例

```java
@Component
public class JdbcChatMemoryStore implements ChatMemoryStore {

    @Autowired
    private JdbcTemplate jdbc;

    @Override
    public List<ChatMessage> getMessages(Object memoryId) {
        String json = jdbc.queryForObject(
            "SELECT messages FROM chat_memory WHERE memory_id = ?",
            String.class, memoryId.toString()
        );
        return json == null ? new ArrayList<>() : ChatMessageDeserializer.messagesFromJson(json);
    }

    @Override
    public void updateMessages(Object memoryId, List<ChatMessage> messages) {
        String json = ChatMessageSerializer.messagesToJson(messages);
        jdbc.update(
            "INSERT INTO chat_memory (memory_id, messages) VALUES (?, ?) " +
            "ON DUPLICATE KEY UPDATE messages = ?",
            memoryId.toString(), json, json
        );
    }

    @Override
    public void deleteMessages(Object memoryId) {
        jdbc.update("DELETE FROM chat_memory WHERE memory_id = ?", memoryId.toString());
    }
}
```

### 使用持久化存储

```java
ChatMemory memory = MessageWindowChatMemory.builder()
        .id("user-1")
        .maxMessages(20)
        .chatMemoryStore(redisChatMemoryStore)  // 注入持久化实现
        .build();
```

或在多用户模式下：

```java
Assistant assistant = AiServices.builder(Assistant.class)
        .chatLanguageModel(model)
        .chatMemoryProvider(memoryId ->
            MessageWindowChatMemory.builder()
                .id(memoryId)
                .maxMessages(20)
                .chatMemoryStore(redisChatMemoryStore)
                .build())
        .build();
```

## Spring Boot 自动配置

```yaml
langchain4j:
  open-ai:
    chat-model:
      api-key: ${OPENAI_API_KEY}
      model-name: gpt-4o
```

Spring Boot Starter 会自动创建 `ChatMemory` Bean，但默认是内存存储。生产环境建议自定义 `ChatMemoryStore`。

## 记忆策略选择

| 场景 | 推荐方案 |
|------|---------|
| 简单问答 | `MessageWindowChatMemory(maxMessages=10)` |
| 长对话 | `TokenWindowChatMemory(maxTokens=4000)` |
| 多用户 | `@MemoryId` + `chatMemoryProvider` |
| 生产环境 | 自定义 `ChatMemoryStore`（Redis/DB） |
| 会话超时 | Redis TTL 或定时清理 |

## 最佳实践

1. **窗口大小权衡**：太小会丢失上下文，太大会浪费 Token 和增加延迟
2. **SystemMessage 保留**：默认行为会保留系统提示，确保 AI 角色不丢失
3. **生产必须持久化**：内存存储在服务重启后丢失，用 Redis 或数据库
4. **TTL 控制**：给对话记忆设置过期时间，避免无限增长
5. **多用户必用 @MemoryId**：否则所有用户共享一个对话上下文

## 相关页面

- [[langchain4j-ai-services]] — AI Services 核心机制
- [[langchain4j-tools]] — 工具调用
- [[langchain4j-quickstart]] — 快速开始
- [[langchain4j-overview]] — 框架概述
