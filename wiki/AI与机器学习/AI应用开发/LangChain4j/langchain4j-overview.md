# LangChain4j 框架概述

**摘要**：LangChain4j 是 Java 生态中最成熟的 LLM 应用开发框架，提供统一的模型抽象、AI Services、工具调用、RAG 和多 Agent 编排能力。
**标签**：#LangChain4j #Java #LLM #框架 #Agent
**创建日期**：2026-05-08
**最后更新**：2026-05-08
**来源**：https://docs.langchain4j.dev

---

## 什么是 LangChain4j

LangChain4j 是一个 Java 框架，用于构建基于大语言模型（LLM）的应用程序。它提供了：

- **统一的模型抽象**：一套接口适配 15+ LLM 提供商（OpenAI、Anthropic、Ollama、通义千问等）
- **AI Services**：通过 Java 接口 + 注解声明式定义 AI 交互
- **工具调用（Function Calling）**：让 LLM 调用 Java 方法
- **RAG（检索增强生成）**：完整的文档加载→分块→嵌入→检索→生成管线
- **多 Agent 编排**：声明式注解定义 Agent 协作模式
- **对话记忆**：自动管理多轮对话历史

## 核心架构

```
┌─────────────────────────────────────────────┐
│              AI Services（声明式接口）          │
├─────────────────────────────────────────────┤
│  ChatLanguageModel  │  Tools  │  ChatMemory  │
├─────────────────────────────────────────────┤
│         RAG（ContentRetriever）              │
├─────────────────────────────────────────────┤
│    模型提供商适配层（OpenAI / Ollama / ...）    │
└─────────────────────────────────────────────┘
```

### 核心组件

| 组件 | 职责 |
|------|------|
| `ChatLanguageModel` | 统一的聊天模型接口 |
| `AiServices` | 将 Java 接口代理为 AI 调用 |
| `@Tool` | 标注可被 AI 调用的 Java 方法 |
| `ChatMemory` | 管理对话历史 |
| `ContentRetriever` | RAG 检索器 |
| `EmbeddingModel` | 文本向量化模型 |
| `EmbeddingStore` | 向量存储 |

## 支持的模型提供商

| 提供商 | 模块名 |
|--------|--------|
| OpenAI | `langchain4j-open-ai` |
| Anthropic | `langchain4j-anthropic` |
| Ollama（本地） | `langchain4j-ollama` |
| 通义千问 | `langchain4j-dashscope` |
| Azure OpenAI | `langchain4j-azure-open-ai` |
| Google Gemini | `langchain4j-google-ai-gemini` |
| Mistral | `langchain4j-mistral-ai` |
| Hugging Face | `langchain4j-hugging-face` |

## 与其他框架对比

| 维度 | LangChain4j | Spring AI | LangChain (Python) |
|------|-------------|-----------|-------------------|
| 语言 | Java | Java | Python/JS |
| Agent 成熟度 | 高（多 Agent 注解） | 中等 | 高 |
| Spring 集成 | starter 支持 | 原生 | 无 |
| 社区活跃度 | 高 | 中等 | 极高 |
| 学习曲线 | 中等 | 低（Spring 用户） | 低 |

## 适用场景

- **企业级 Java 项目**需要集成 LLM 能力
- **Spring Boot 项目**快速接入 AI
- **需要工具调用**的智能 Agent
- **知识库问答系统**（RAG）
- **多 Agent 协作**的复杂业务流程

## Maven 依赖

```xml
<!-- BOM 版本管理 -->
<dependencyManagement>
    <dependencies>
        <dependency>
            <groupId>dev.langchain4j</groupId>
            <artifactId>langchain4j-bom</artifactId>
            <version>1.0.0-beta1</version>
            <type>pom</type>
            <scope>import</scope>
        </dependency>
    </dependencies>
</dependencyManagement>

<!-- 核心依赖 -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j</artifactId>
</dependency>

<!-- OpenAI 模型 -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-open-ai</artifactId>
</dependency>
```

## 相关页面

- [[langchain4j-quickstart]] — 快速开始（Spring Boot 集成）
- [[langchain4j-ai-services]] — AI Services 核心机制
- [[langchain4j-tools]] — 工具调用详解
- [[langchain4j-memory]] — 对话记忆管理
- [[langchain4j-rag]] — RAG 检索增强生成
- [[langchain4j-agents]] — 多 Agent 编排
