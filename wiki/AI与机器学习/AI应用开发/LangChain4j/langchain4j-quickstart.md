# LangChain4j 快速开始

**摘要**：从零开始在 Spring Boot 项目中集成 LangChain4j，包括依赖配置、模型接入、第一个 AI Service 创建。
**标签**：#LangChain4j #SpringBoot #快速开始 #配置
**创建日期**：2026-05-08
**最后更新**：2026-05-08
**来源**：https://docs.langchain4j.dev

---

## 前置条件

- Java 17+
- Spring Boot 3.x
- Maven 或 Gradle
- 一个 LLM API Key（OpenAI / 通义千问 / Ollama 本地模型）

## 方式一：Spring Boot Starter（推荐）

### 1. 添加依赖

```xml
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-spring-boot-starter</artifactId>
    <version>1.0.0-beta1</version>
</dependency>

<!-- 选择一个模型提供商 -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-open-ai-spring-boot-starter</artifactId>
    <version>1.0.0-beta1</version>
</dependency>
```

### 2. 配置 application.yml

```yaml
langchain4j:
  open-ai:
    chat-model:
      api-key: ${OPENAI_API_KEY}
      model-name: gpt-4o
      temperature: 0.7
      max-tokens: 2000
```

### 3. 定义 AI Service 接口

```java
public interface Assistant {

    @SystemMessage("你是一个友好的助手，用中文回答问题。")
    String chat(@UserMessage String message);
}
```

### 4. 注册为 Spring Bean

```java
@Configuration
class AiConfig {

    @Bean
    Assistant assistant(ChatLanguageModel model) {
        return AiServices.builder(Assistant.class)
                .chatLanguageModel(model)
                .chatMemory(MessageWindowChatMemory.withMaxMessages(20))
                .build();
    }
}
```

### 5. 在 Controller 中使用

```java
@RestController
@RequestMapping("/api/chat")
public class ChatController {

    private final Assistant assistant;

    public ChatController(Assistant assistant) {
        this.assistant = assistant;
    }

    @PostMapping
    public String chat(@RequestBody String message) {
        return assistant.chat(message);
    }
}
```

## 方式二：纯 Java（不依赖 Spring）

```java
ChatLanguageModel model = OpenAiChatModel.builder()
        .apiKey(System.getenv("OPENAI_API_KEY"))
        .modelName("gpt-4o")
        .build();

// 直接调用
String answer = model.chat("什么是 LangChain4j？");
System.out.println(answer);

// 通过 AI Service 调用
Assistant assistant = AiServices.builder(Assistant.class)
        .chatLanguageModel(model)
        .build();

String response = assistant.chat("你好");
```

## 使用 Ollama 本地模型

无需 API Key，适合开发调试：

```yaml
langchain4j:
  ollama:
    chat-model:
      base-url: http://localhost:11434
      model-name: qwen2.5:7b
      temperature: 0.7
```

```xml
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-ollama-spring-boot-starter</artifactId>
    <version>1.0.0-beta1</version>
</dependency>
```

## 使用通义千问

```yaml
langchain4j:
  dashscope:
    chat-model:
      api-key: ${DASHSCOPE_API_KEY}
      model-name: qwen-max
```

```xml
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-dashscope-spring-boot-starter</artifactId>
    <version>1.0.0-beta1</version>
</dependency>
```

## 流式响应（Streaming）

```java
public interface StreamingAssistant {

    @SystemMessage("你是一个友好的助手")
    TokenStream chat(@UserMessage String message);
}
```

```java
@Bean
StreamingAssistant streamingAssistant(StreamingChatLanguageModel model) {
    return AiServices.builder(StreamingAssistant.class)
            .streamingChatLanguageModel(model)
            .build();
}
```

Controller 中使用 SSE 推送：

```java
@GetMapping(value = "/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
public Flux<String> stream(@RequestParam String message) {
    return Flux.create(sink -> {
        streamingAssistant.chat(message)
                .onPartialResponse(sink::next)
                .onCompleteResponse(r -> sink.complete())
                .onError(sink::error)
                .start();
    });
}
```

## Vue3 前端对接示例

```javascript
// 流式接收 SSE
const eventSource = new EventSource(`/api/chat/stream?message=${encodeURIComponent(msg)}`);

eventSource.onmessage = (event) => {
  response.value += event.data;
};

eventSource.onerror = () => {
  eventSource.close();
};
```

## 项目结构建议（Vue3 + Spring Boot）

```
my-ai-app/
├── frontend/               # Vue3 项目
│   ├── src/
│   │   ├── views/ChatView.vue
│   │   └── api/chat.ts
│   └── package.json
├── backend/                # Spring Boot 项目
│   ├── src/main/java/
│   │   ├── config/AiConfig.java
│   │   ├── service/Assistant.java
│   │   ├── controller/ChatController.java
│   │   └── tools/           # AI 可调用的工具
│   ├── src/main/resources/
│   │   └── application.yml
│   └── pom.xml
└── README.md
```

## 常见问题

### API Key 安全
不要将 API Key 硬编码到代码中，使用环境变量或 Spring 配置加密：

```yaml
langchain4j:
  open-ai:
    chat-model:
      api-key: ${OPENAI_API_KEY}  # 从环境变量读取
```

### 网络代理
国内访问 OpenAI 需要代理：

```java
OpenAiChatModel.builder()
    .apiKey(key)
    .proxy(new Proxy(Proxy.Type.HTTP, new InetSocketAddress("127.0.0.1", 7890)))
    .build();
```

## 相关页面

- [[langchain4j-overview]] — 框架概述
- [[langchain4j-ai-services]] — AI Services 详解
- [[langchain4j-tools]] — 工具调用
- [[langchain4j-memory]] — 对话记忆
