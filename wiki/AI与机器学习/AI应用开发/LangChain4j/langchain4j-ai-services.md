# LangChain4j AI Services 核心机制

**摘要**：AI Services 是 LangChain4j 的核心抽象，通过 Java 接口 + 注解声明式定义 AI 交互，支持系统提示、用户消息模板、结构化输出和流式响应。
**标签**：#LangChain4j #AIServices #注解 #接口 #声明式
**创建日期**：2026-05-08
**最后更新**：2026-05-08
**来源**：https://docs.langchain4j.dev

---

## 概念

AI Services 是 LangChain4j 的核心设计模式：

- 你定义一个 **Java 接口**
- 用注解描述 AI 的行为（系统提示、消息模板等）
- LangChain4j 自动生成代理实现，将方法调用转换为 LLM 请求

这类似于 MyBatis 的 Mapper 接口或 Spring Data 的 Repository——声明意图，框架实现细节。

## 基本用法

```java
public interface Assistant {

    @SystemMessage("你是一个专业的Java开发助手")
    String chat(@UserMessage String userMessage);
}
```

构建实例：

```java
Assistant assistant = AiServices.builder(Assistant.class)
        .chatLanguageModel(model)
        .build();

String answer = assistant.chat("什么是依赖注入？");
```

## 核心注解

### @SystemMessage — 系统提示

定义 AI 的角色和行为约束：

```java
public interface CodeReviewer {

    @SystemMessage("""
        你是一个严格的代码审查专家。
        审查重点：安全漏洞、性能问题、代码规范。
        输出格式：问题列表 + 修复建议。
        """)
    String review(@UserMessage String code);
}
```

也可以从资源文件加载：

```java
@SystemMessage(fromResource = "prompts/reviewer-system.txt")
String review(@UserMessage String code);
```

### @UserMessage — 用户消息模板

支持变量插值：

```java
public interface Translator {

    @SystemMessage("你是一个专业翻译")
    @UserMessage("请将以下{{source}}文本翻译为{{target}}：\n\n{{text}}")
    String translate(@V("source") String sourceLang,
                     @V("target") String targetLang,
                     @V("text") String text);
}
```

### @V — 模板变量绑定

将方法参数绑定到消息模板中的 `{{变量名}}`：

```java
@UserMessage("分析{{language}}代码的性能：\n```\n{{code}}\n```")
String analyzePerformance(@V("language") String lang, @V("code") String code);
```

### @MemoryId — 多用户隔离

用于区分不同用户的对话记忆：

```java
public interface Assistant {

    @SystemMessage("你是一个友好的助手")
    String chat(@MemoryId String usedId, @UserMessage String message);
}
```

构建时需要提供 `ChatMemoryProvider`：

```java
Assistant assistant = AiServices.builder(Assistant.class)
        .chatLanguageModel(model)
        .chatMemoryProvider(memoryId ->
            MessageWindowChatMemory.builder()
                .id(memoryId)
                .maxMessages(20)
                .build())
        .build();

// 不同用户的对话互相隔离
assistant.chat("user-1", "我叫张三");
assistant.chat("user-2", "我叫李四");
assistant.chat("user-1", "我叫什么？"); // → "你叫张三"
```

## 结构化输出

AI Services 支持将 LLM 输出自动解析为 Java 对象：

### 返回枚举

```java
enum Sentiment { POSITIVE, NEGATIVE, NEUTRAL }

public interface SentimentAnalyzer {

    @UserMessage("分析以下文本的情感倾向：{{text}}")
    Sentiment analyze(@V("text") String text);
}
```

### 返回 POJO

```java
record PersonInfo(String name, int age, String occupation) {}

public interface InfoExtractor {

    @UserMessage("从以下文本中提取人物信息：{{text}}")
    PersonInfo extract(@V("text") String text);
}
```

### 返回 List

```java
public interface TaskExtractor {

    @UserMessage("从会议纪要中提取所有待办事项：{{text}}")
    List<String> extractTasks(@V("text") String text);
}
```

### 返回 Result<T>（带元数据）

```java
public interface Assistant {

    Result<String> chat(@UserMessage String message);
}

Result<String> result = assistant.chat("你好");
String text = result.content();          // AI 回复内容
TokenUsage usage = result.tokenUsage();  // token 消耗
FinishReason reason = result.finishReason(); // 结束原因
```

## 流式响应

使用 `TokenStream` 作为返回类型实现流式输出：

```java
public interface StreamingAssistant {

    @SystemMessage("你是一个友好的助手")
    TokenStream chat(@UserMessage String message);
}
```

```java
StreamingAssistant assistant = AiServices.builder(StreamingAssistant.class)
        .streamingChatLanguageModel(streamingModel)
        .build();

assistant.chat("讲一个故事")
    .onPartialResponse(partial -> System.out.print(partial))
    .onCompleteResponse(response -> System.out.println("\n[完成]"))
    .onError(error -> error.printStackTrace())
    .start();
```

## 组合多个能力

一个 AI Service 可以同时拥有记忆、工具、RAG：

```java
Assistant assistant = AiServices.builder(Assistant.class)
        .chatLanguageModel(model)
        .chatMemory(MessageWindowChatMemory.withMaxMessages(20))
        .tools(new DatabaseTool(), new WebSearchTool())
        .contentRetriever(embeddingStoreRetriever)
        .build();
```

## 多方法接口

一个接口可以定义多个方法，每个方法有独立的提示：

```java
public interface MultiAssistant {

    @SystemMessage("你是代码助手，只输出代码，不要解释")
    String generateCode(@UserMessage String requirement);

    @SystemMessage("你是代码审查专家")
    String reviewCode(@UserMessage String code);

    @SystemMessage("你是技术文档写手")
    String writeDoc(@UserMessage String code);
}
```

## 最佳实践

1. **System Message 要具体**：明确角色、输出格式、约束条件
2. **善用模板变量**：比字符串拼接更清晰，更容易维护
3. **选择合适的返回类型**：需要结构化数据就定义 POJO，不要总返回 String
4. **流式用于 UI**：用户可见的交互场景用 TokenStream，后台处理用同步
5. **接口按职责拆分**：不要把所有功能塞进一个接口

## 相关页面

- [[langchain4j-overview]] — 框架概述
- [[langchain4j-tools]] — 工具调用（@Tool 注解）
- [[langchain4j-memory]] — 对话记忆详解
- [[langchain4j-quickstart]] — 快速开始
