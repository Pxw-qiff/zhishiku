# LLM上下文窗口压缩策略 — 业务背景

**摘要**：LLM上下文窗口压缩策略的业务背景部分。
**标签**：#LLM优化 #上下文管理 #内存优化 #压缩算法
**创建日期**：2026-04-09
**来源**：从 [[llm-上下文窗口压缩策略]] 拆分

---

## 业务背景

在长对话AI应用中，面临的核心挑战是LLM的上下文窗口限制：

1. **Token限制约束**：Claude-3.5-Sonnet有200K token限制，长对话很容易超出
2. **成本控制压力**：更长的上下文意味着更高的API调用成本
3. **响应速度要求**：过长的上下文会显著增加LLM处理时间
4. **内存使用优化**：本地存储的对话历史不断增长，占用大量内存

claude-code项目作为一个持续运行的CLI AI助手，用户会话时间很长，单个会话可能包含数百轮对话和大量工具调用结果。如果不进行有效的上下文管理，系统将很快变得不可用。

项目通过实现智能的上下文压缩策略，在保持对话连贯性的前提下，有效控制了上下文窗口大小和系统资源使用。


## 业务规则与数据设计

### 核心压缩策略

```typescript
// 压缩触发条件
interface CompactionTrigger {
  tokenThreshold: number;        // Token数量阈值
  messageCountThreshold: number; // 消息数量阈值
  memoryUsageThreshold: number;  // 内存使用阈值
  timeBasedTrigger: number;     // 时间间隔触发（秒）
}

// 消息重要性评级
enum MessagePriority {
  CRITICAL = 'critical',     // 系统消息、错误信息
  HIGH = 'high',            // 用户指令、重要决策
  MEDIUM = 'medium',        // 助手回复、工具结果
  LOW = 'low'               // 中间步骤、临时状态
}

// 压缩配置
interface CompactionConfig {
  strategy: 'sliding_window' | 'importance_based' | 'hybrid';
  preserveRecent: number;    // 保留最近N条消息
  preserveRatio: number;     // 保留百分比
  compressionRatio: number;  // 目标压缩比
  enableSummary: boolean;    // 是否生成摘要
}
```

### 分层压缩架构

```mermaid
graph TD
    A[对话消息] --> B[消息分类器]
    B --> C[重要性评分]
    C --> D{触发压缩?}
    
    D -->|否| E[继续对话]
    D -->|是| F[压缩策略选择]
    
    F --> G[滑动窗口压缩]
    F --> H[重要性压缩]
    F --> I[混合压缩]
    
    G --> J[保留最近消息]
    H --> K[保留高价值消息]
    I --> L[组合策略]
    
    J --> M[生成压缩边界]
    K --> M
    L --> M
    
    M --> N[更新上下文]
    N --> E
```


## 相关页面
- [[llm-上下文窗口压缩策略]] — 总览