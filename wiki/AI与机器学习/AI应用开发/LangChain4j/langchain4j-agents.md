# LangChain4j 多 Agent 编排

**摘要**：LangChain4j 提供声明式注解（@Agent、@SupervisorAgent、@ParallelAgent 等）实现多 Agent 协作，支持串行、并行、监督者和条件分支等编排模式。
**标签**：#LangChain4j #Agent #多Agent #编排 #协作
**创建日期**：2026-05-08
**最后更新**：2026-05-08
**来源**：https://docs.langchain4j.dev

---

## 为什么需要多 Agent

单个 Agent 适合简单任务，但复杂业务需要多个 Agent 协作：

- **代码生成**：编码 Agent → 审查 Agent → 测试 Agent
- **内容创作**：研究 Agent → 写作 Agent → 编辑 Agent
- **客服系统**：路由 Agent → 专业领域 Agent → 质检 Agent
- **数据分析**：采集 Agent → 清洗 Agent → 分析 Agent → 可视化 Agent

## 编排模式

LangChain4j 支持以下多 Agent 编排模式：

| 模式 | 注解 | 说明 |
|------|------|------|
| 顺序执行 | `@Agent` (链式) | Agent 按顺序执行，前一个的输出是后一个的输入 |
| 并行执行 | `@ParallelAgent` | 多个 Agent 同时执行，结果聚合 |
| 监督者 | `@SupervisorAgent` | 一个 Agent 负责调度其他 Agent |
| 条件分支 | `@ConditionalAgent` | 根据条件选择不同的 Agent 执行 |
| 循环 | `@LoopAgent` | 重复执行直到满足条件 |

## 顺序执行（链式）

```java
@Agent(name = "researcher")
public interface ResearchAgent {
    @SystemMessage("你是一个研究员，负责收集和整理信息。")
    String research(@UserMessage String topic);
}

@Agent(name = "writer")
public interface WriterAgent {
    @SystemMessage("你是一个技术写手，根据研究资料撰写文章。")
    String write(@UserMessage String researchResult);
}

@Agent(name = "editor")
public interface EditorAgent {
    @SystemMessage("你是一个编辑，负责润色和校对文章。")
    String edit(@UserMessage String draft);
}
```

串联执行：

```java
String research = researchAgent.research("LangChain4j 最新特性");
String draft = writerAgent.write(research);
String article = editorAgent.edit(draft);
```

## 并行执行

多个 Agent 同时工作，提高效率：

```java
@ParallelAgent(agents = {"security-reviewer", "performance-reviewer", "style-reviewer"})
public interface CodeReviewTeam {
    String review(@UserMessage String code);
}
```

三个审查 Agent 并行分析代码，结果自动聚合。

## 监督者模式

一个监督者 Agent 动态决定调用哪个子 Agent：

```java
@SupervisorAgent(
    agents = {"sql-agent", "chart-agent", "report-agent"},
    systemMessage = """
        你是一个数据分析主管。根据用户需求，决定使用哪个团队成员：
        - sql-agent：执行数据库查询
        - chart-agent：生成图表
        - report-agent：撰写分析报告
        你可以多次调用不同成员，直到任务完成。
        """
)
public interface DataAnalysisTeam {
    String analyze(@UserMessage String request);
}
```

监督者会根据任务需求自主决定：
1. 先让 sql-agent 查询数据
2. 再让 chart-agent 生成图表
3. 最后让 report-agent 汇总报告

## 条件分支

根据输入条件路由到不同的 Agent：

```java
@ConditionalAgent(
    router = "intent-classifier",
    routes = {
        @Route(condition = "technical", agent = "tech-support"),
        @Route(condition = "billing", agent = "billing-support"),
        @Route(condition = "general", agent = "general-support")
    }
)
public interface CustomerService {
    String handle(@UserMessage String customerQuery);
}
```

`intent-classifier` Agent 先分类用户意图，再路由到对应的专业 Agent。

## 循环模式

重复执行直到满足退出条件：

```java
@LoopAgent(
    agent = "code-improver",
    maxIterations = 3,
    exitCondition = "代码质量评分达到 8 分以上"
)
public interface CodeOptimizer {
    String optimize(@UserMessage String code);
}
```

## 实战：代码生成流水线

```java
// 1. 需求分析 Agent
@Agent(name = "analyst")
public interface AnalystAgent {
    @SystemMessage("""
        你是需求分析师。分析用户的需求描述，输出：
        1. 功能点列表
        2. 技术约束
        3. 接口设计建议
        """)
    String analyze(@UserMessage String requirement);
}

// 2. 编码 Agent
@Agent(name = "coder")
public interface CoderAgent {
    @SystemMessage("""
        你是 Java 开发工程师。根据需求分析结果编写代码。
        要求：使用 Spring Boot，遵循 RESTful 规范。
        """)
    @Tool 注解的方法可以让你读写文件
    String code(@UserMessage String analysis);
}

// 3. 测试 Agent
@Agent(name = "tester")
public interface TesterAgent {
    @SystemMessage("""
        你是测试工程师。为给定的代码编写单元测试。
        使用 JUnit 5 + Mockito。覆盖正常流程和边界情况。
        """)
    String writeTests(@UserMessage String code);
}

// 4. 审查 Agent
@Agent(name = "reviewer")
public interface ReviewerAgent {
    @SystemMessage("""
        你是代码审查专家。审查代码质量，关注：
        安全漏洞、性能问题、可维护性、代码规范。
        输出：问题列表 + 修改建议 + 通过/不通过。
        """)
    String review(@UserMessage String code);
}
```

编排执行：

```java
@Service
public class CodePipelineService {

    private final AnalystAgent analyst;
    private final CoderAgent coder;
    private final TesterAgent tester;
    private final ReviewerAgent reviewer;

    public CodePipelineResult execute(String requirement) {
        String analysis = analyst.analyze(requirement);
        String code = coder.code(analysis);
        String tests = tester.writeTests(code);
        String review = reviewer.review(code);
        return new CodePipelineResult(analysis, code, tests, review);
    }
}
```

## 实战：智能客服系统

```java
// 意图分类 Agent
@Agent(name = "router")
public interface RouterAgent {
    @SystemMessage("""
        分类用户意图，返回以下之一：
        - TECHNICAL：技术问题
        - ORDER：订单相关
        - REFUND：退款相关
        - GENERAL：一般咨询
        """)
    Intent classify(@UserMessage String query);
}

// 技术支持 Agent（带工具）
@Agent(name = "tech-support")
public interface TechSupportAgent {
    @SystemMessage("你是技术支持专家，可以查询知识库和系统日志")
    String support(@UserMessage String query);
}

// 订单 Agent（带工具）
@Agent(name = "order-support")
public interface OrderSupportAgent {
    @SystemMessage("你是订单客服，可以查询和修改订单")
    String handle(@UserMessage String query);
}
```

## Agent 间通信

Agent 之间通过文本消息传递信息。前一个 Agent 的输出就是下一个 Agent 的输入。

关键设计原则：
- 每个 Agent 的 SystemMessage 要明确定义输入输出格式
- Agent 间传递的信息要结构化（如 JSON 或固定格式）
- 监督者 Agent 需要清楚每个子 Agent 的能力边界

## 与工具结合

每个 Agent 可以拥有独立的工具集：

```java
// 研究 Agent 有搜索工具
ResearchAgent researchAgent = AiServices.builder(ResearchAgent.class)
        .chatLanguageModel(model)
        .tools(new WebSearchTool())
        .build();

// 编码 Agent 有文件操作工具
CoderAgent coderAgent = AiServices.builder(CoderAgent.class)
        .chatLanguageModel(model)
        .tools(new FileTool(), new ShellTool())
        .build();

// 数据 Agent 有数据库工具
DataAgent dataAgent = AiServices.builder(DataAgent.class)
        .chatLanguageModel(model)
        .tools(new DatabaseTool())
        .build();
```

## 最佳实践

1. **职责单一**：每个 Agent 只负责一个明确的任务
2. **提示要详细**：SystemMessage 中明确输入格式、输出格式、行为约束
3. **错误处理**：监督者 Agent 应能处理子 Agent 的失败情况
4. **限制迭代**：循环模式设置 maxIterations 防止无限循环
5. **日志追踪**：记录每个 Agent 的输入输出，便于调试
6. **渐进复杂**：先从简单的两个 Agent 链开始，逐步增加复杂度

## 相关页面

- [[langchain4j-overview]] — 框架概述
- [[langchain4j-tools]] — 工具调用（Agent 的执行能力）
- [[langchain4j-ai-services]] — AI Services 核心机制
- [[langchain4j-memory]] — 对话记忆
- [[swarm-多代理协作系统实现]] — Swarm 多代理协作（TypeScript 实现，进程级隔离）
