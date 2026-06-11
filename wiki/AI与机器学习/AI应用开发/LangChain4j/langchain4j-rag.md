# LangChain4j RAG 检索增强生成

**摘要**：RAG 让 AI 基于你的私有数据回答问题，包含文档加载、分块、向量化、存储、检索和生成的完整管线。
**标签**：#LangChain4j #RAG #向量检索 #嵌入 #知识库问答
**创建日期**：2026-05-08
**最后更新**：2026-05-08
**来源**：https://docs.langchain4j.dev

---

## 什么是 RAG

RAG（Retrieval-Augmented Generation，检索增强生成）解决 LLM 的两个核心问题：

1. **知识过时**：LLM 的训练数据有截止日期
2. **缺乏私有知识**：LLM 不知道你公司的文档、数据库内容

RAG 的思路：先从你的知识库中检索相关内容，再把内容作为上下文发给 LLM 生成回答。

```
用户提问 → 向量检索 → 找到相关文档片段 → 拼入 Prompt → LLM 生成回答
```

## 两个阶段

### 阶段一：索引（Indexing）— 离线准备

```
原始文档 → 文档加载 → 文本分块 → 向量化（Embedding） → 存入向量数据库
```

### 阶段二：检索 + 生成（Retrieval + Generation）— 在线查询

```
用户提问 → 问题向量化 → 在向量库中查相似片段 → 片段 + 问题拼入 Prompt → LLM 回答
```

## 索引阶段实现

### 1. 文档加载

LangChain4j 支持多种文档格式：

```java
// 纯文本
Document doc = FileSystemDocumentLoader.loadDocument("data/guide.txt");

// PDF（需要 langchain4j-document-parser-apache-tika 依赖）
Document pdf = FileSystemDocumentLoader.loadDocument(
    "data/report.pdf", new ApacheTikaDocumentParser()
);

// 批量加载目录
List<Document> docs = FileSystemDocumentLoader.loadDocuments("data/docs/");

// 带递归的目录加载
List<Document> allDocs = FileSystemDocumentLoader.loadDocuments(
    "data/", PathMatcher.glob("**/*.{txt,pdf,md}")
);
```

支持的格式（通过 Apache Tika）：PDF、Word、Excel、PPT、HTML、Markdown、纯文本等。

### 2. 文本分块（Splitting）

长文档需要切分为适合嵌入的片段：

```java
// 按字符数分块，带重叠
DocumentSplitter splitter = DocumentSplitters.recursive(
    500,    // 每块最大 500 字符
    50      // 相邻块重叠 50 字符
);

List<TextSegment> segments = splitter.splitAll(docs);
```

分块策略：

| 策略 | 说明 |
|------|------|
| `recursive(maxSize, overlap)` | 递归分割，优先按段落→句子→字符 |
| `byParagraph()` | 按段落分割 |
| `bySentence()` | 按句子分割 |
| `byCharacter(maxSize, overlap)` | 按字符数分割 |

### 3. 向量化（Embedding）

将文本片段转换为向量：

```java
// OpenAI 嵌入模型
EmbeddingModel embeddingModel = OpenAiEmbeddingModel.builder()
        .apiKey(System.getenv("OPENAI_API_KEY"))
        .modelName("text-embedding-3-small")
        .build();

// 本地 Ollama 嵌入模型
EmbeddingModel embeddingModel = OllamaEmbeddingModel.builder()
        .baseUrl("http://localhost:11434")
        .modelName("nomic-embed-text")
        .build();
```

### 4. 向量存储

```java
// 内存存储（开发用）
EmbeddingStore<TextSegment> store = new InMemoryEmbeddingStore<>();

// 存入向量
EmbeddingStoreIngestor ingestor = EmbeddingStoreIngestor.builder()
        .documentSplitter(DocumentSplitters.recursive(500, 50))
        .embeddingModel(embeddingModel)
        .embeddingStore(store)
        .build();

ingestor.ingest(docs);  // 一步完成：分块 → 嵌入 → 存储
```

支持的向量数据库：

| 向量库 | 模块 |
|--------|------|
| 内存 | 内置（`InMemoryEmbeddingStore`） |
| Chroma | `langchain4j-chroma` |
| Milvus | `langchain4j-milvus` |
| Pinecone | `langchain4j-pinecone` |
| PGVector | `langchain4j-pgvector` |
| Elasticsearch | `langchain4j-elasticsearch` |
| Redis | `langchain4j-redis` |
| Qdrant | `langchain4j-qdrant` |

## 检索阶段实现

### ContentRetriever

```java
ContentRetriever retriever = EmbeddingStoreContentRetriever.builder()
        .embeddingStore(store)
        .embeddingModel(embeddingModel)
        .maxResults(5)          // 返回最相关的 5 个片段
        .minScore(0.7)          // 最低相似度阈值
        .build();
```

### 集成到 AI Service

```java
public interface KnowledgeAssistant {

    @SystemMessage("""
        你是一个知识库问答助手。
        根据提供的上下文信息回答用户问题。
        如果上下文中没有相关信息，请明确告知。
        """)
    String answer(@UserMessage String question);
}

KnowledgeAssistant assistant = AiServices.builder(KnowledgeAssistant.class)
        .chatLanguageModel(model)
        .contentRetriever(retriever)
        .build();

String answer = assistant.answer("我们的退款政策是什么？");
```

## 完整 Spring Boot 配置

### pom.xml

```xml
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-spring-boot-starter</artifactId>
</dependency>
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-open-ai-spring-boot-starter</artifactId>
</dependency>
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-document-parser-apache-tika</artifactId>
</dependency>
<!-- 向量库选一个 -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-pgvector</artifactId>
</dependency>
```

### application.yml

```yaml
langchain4j:
  open-ai:
    chat-model:
      api-key: ${OPENAI_API_KEY}
      model-name: gpt-4o
    embedding-model:
      api-key: ${OPENAI_API_KEY}
      model-name: text-embedding-3-small
```

### 配置类

```java
@Configuration
public class RagConfig {

    @Bean
    EmbeddingStore<TextSegment> embeddingStore() {
        return new InMemoryEmbeddingStore<>();
    }

    @Bean
    ContentRetriever contentRetriever(
            EmbeddingStore<TextSegment> store,
            EmbeddingModel embeddingModel) {
        return EmbeddingStoreContentRetriever.builder()
                .embeddingStore(store)
                .embeddingModel(embeddingModel)
                .maxResults(5)
                .minScore(0.7)
                .build();
    }

    @Bean
    KnowledgeAssistant knowledgeAssistant(
            ChatLanguageModel model,
            ContentRetriever retriever) {
        return AiServices.builder(KnowledgeAssistant.class)
                .chatLanguageModel(model)
                .contentRetriever(retriever)
                .chatMemory(MessageWindowChatMemory.withMaxMessages(10))
                .build();
    }
}
```

### 文档导入服务

```java
@Service
public class DocumentIngestionService {

    private final EmbeddingStoreIngestor ingestor;

    public DocumentIngestionService(
            EmbeddingModel embeddingModel,
            EmbeddingStore<TextSegment> store) {
        this.ingestor = EmbeddingStoreIngestor.builder()
                .documentSplitter(DocumentSplitters.recursive(500, 50))
                .embeddingModel(embeddingModel)
                .embeddingStore(store)
                .build();
    }

    public void ingestFile(String filePath) {
        Document doc = FileSystemDocumentLoader.loadDocument(filePath);
        ingestor.ingest(doc);
    }

    public void ingestDirectory(String dirPath) {
        List<Document> docs = FileSystemDocumentLoader.loadDocuments(dirPath);
        ingestor.ingest(docs);
    }
}
```

## 高级特性

### 查询转换（Query Transformation）

优化用户的查询以提高检索效果：

```java
QueryTransformer transformer = CompressingQueryTransformer.builder()
        .chatLanguageModel(model)
        .build();
```

### 重排序（Re-ranking）

对检索结果重新排序，提高相关性：

```java
ContentRetriever retriever = EmbeddingStoreContentRetriever.builder()
        .embeddingStore(store)
        .embeddingModel(embeddingModel)
        .maxResults(20)  // 先取多一些
        .build();

// 使用 Cohere 重排序
ContentAggregator aggregator = ReRankingContentAggregator.builder()
        .scoringModel(cohereScoringModel)
        .build();
```

### 元数据过滤

```java
Document doc = Document.from("内容...", Metadata.from("department", "engineering"));

// 检索时按元数据过滤
Filter filter = metadataKey("department").isEqualTo("engineering");

ContentRetriever retriever = EmbeddingStoreContentRetriever.builder()
        .embeddingStore(store)
        .embeddingModel(embeddingModel)
        .filter(filter)
        .build();
```

## 完整流程图

```
                     索引阶段（离线）
  ┌──────────────────────────────────────┐
  │  PDF/Word/MD → 加载 → 分块 → 嵌入 → 存储 │
  └──────────────────────────────────────┘
                         ↓ 向量数据库
                     查询阶段（在线）
  ┌──────────────────────────────────────┐
  │  用户提问 → 嵌入 → 相似搜索 → Top-K 片段  │
  │       ↓                              │
  │  SystemMessage + 片段 + 问题 → LLM     │
  │       ↓                              │
  │  生成基于上下文的回答                    │
  └──────────────────────────────────────┘
```

## 最佳实践

1. **分块大小**：通常 300-500 字符，太大噪声多，太小缺乏上下文
2. **重叠区域**：10-20% 重叠防止信息在边界断裂
3. **相似度阈值**：设置 minScore 过滤低质量结果
4. **先检索多再精排**：maxResults 设大，配合 Re-ranking 提高准确率
5. **元数据标注**：给文档添加 metadata，支持混合检索
6. **定期更新**：知识库变更时重新索引

## 相关页面

- [[langchain4j-overview]] — 框架概述
- [[langchain4j-ai-services]] — AI Services 核心机制
- [[langchain4j-memory]] — 对话记忆
- [[langchain4j-quickstart]] — 快速开始
