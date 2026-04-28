# LLM上下文窗口压缩策略 — 关键代码实现

**摘要**：LLM上下文窗口压缩策略的关键代码实现部分。
**标签**：#LLM优化 #上下文管理 #内存优化 #压缩算法
**创建日期**：2026-04-09
**来源**：从 [[llm-上下文窗口压缩策略]] 拆分

---

## 关键代码实现

### 自适应压缩阈值

```typescript
class AdaptiveThresholdManager {
  private performanceHistory: PerformanceMetric[] = [];
  private currentThresholds: CompactionTrigger;
  
  constructor(baseThresholds: CompactionTrigger) {
    this.currentThresholds = { ...baseThresholds };
  }
  
  async adjustThresholds(
    systemMetrics: SystemMetrics,
    userBehavior: UserBehaviorMetrics
  ): Promise<void> {
    
    // 1. 分析系统性能趋势
    const performanceTrend = this.analyzePerformanceTrend();
    
    // 2. 分析用户会话模式
    const sessionPattern = this.analyzeSessionPattern(userBehavior);
    
    // 3. 调整token阈值
    this.adjustTokenThreshold(performanceTrend, sessionPattern);
    
    // 4. 调整内存阈值
    this.adjustMemoryThreshold(systemMetrics);
    
    // 5. 调整时间阈值
    this.adjustTimeThreshold(sessionPattern);
    
    console.log('压缩阈值已调整:', this.currentThresholds);
  }
  
  private adjustTokenThreshold(
    performanceTrend: PerformanceTrend,
    sessionPattern: SessionPattern
  ): void {
    
    const baseThreshold = this.currentThresholds.tokenThreshold;
    let adjustment = 1.0;
    
    // 性能下降时降低阈值
    if (performanceTrend.responseTime > 5000) { // 响应时间>5秒
      adjustment *= 0.8;
    }
    
    // 长会话时提前压缩
    if (sessionPattern.averageSessionLength > 100) { // 超过100轮对话
      adjustment *= 0.9;
    }
    
    // API成本控制
    if (performanceTrend.apiCost > sessionPattern.costBudget) {
      adjustment *= 0.7;
    }
    
    this.currentThresholds.tokenThreshold = Math.round(baseThreshold * adjustment);
  }
  
  private adjustMemoryThreshold(metrics: SystemMetrics): void {
    const availableMemory = metrics.totalMemory - metrics.usedMemory;
    const memoryPressure = metrics.usedMemory / metrics.totalMemory;
    
    if (memoryPressure > 0.8) {
      // 内存压力大，降低阈值
      this.currentThresholds.memoryUsageThreshold *= 0.7;
    } else if (memoryPressure < 0.4) {
      // 内存充足，可以提高阈值
      this.currentThresholds.memoryUsageThreshold *= 1.2;
    }
  }
  
  private analyzeSessionPattern(behavior: UserBehaviorMetrics): SessionPattern {
    return {
      averageSessionLength: behavior.totalMessages / behavior.sessionCount,
      messageFrequency: behavior.totalMessages / behavior.totalTimeHours,
      toolUsageRatio: behavior.toolCalls / behavior.totalMessages,
      costBudget: behavior.maxAcceptableCost || 10 // 默认$10预算
    };
  }
}
```

### 智能摘要生成

```typescript
class CompressionSummaryGenerator {
  async generateSmartSummary(
    removedMessages: Message[],
    retainedMessages: Message[]
  ): Promise<ComprehensiveSummary> {
    
    // 1. 分析被压缩内容的主题
    const topics = await this.extractTopics(removedMessages);
    
    // 2. 识别重要事件和决策
    const keyEvents = this.extractKeyEvents(removedMessages);
    
    // 3. 统计操作类型
    const operationStats = this.analyzeOperations(removedMessages);
    
    // 4. 检测错误和解决方案
    const errorSolutions = this.extractErrorSolutions(removedMessages);
    
    // 5. 生成结构化摘要
    return {
      timespan: this.calculateTimespan(removedMessages),
      messageTypes: this.categorizeMessages(removedMessages),
      topics,
      keyEvents,
      operationStats,
      errorSolutions,
      contextualLinks: this.findContextualLinks(removedMessages, retainedMessages)
    };
  }
  
  private extractTopics(messages: Message[]): string[] {
    // 简化的主题提取：基于关键词频率
    const topicKeywords = new Map<string, number>();
    
    for (const message of messages) {
      const words = message.content.toLowerCase()
        .split(/\W+/)
        .filter(word => word.length > 3);
      
      for (const word of words) {
        topicKeywords.set(word, (topicKeywords.get(word) || 0) + 1);
      }
    }
    
    // 返回最频繁的主题词
    return Array.from(topicKeywords.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 5)
      .map(([word]) => word);
  }
  
  private extractKeyEvents(messages: Message[]): KeyEvent[] {
    const events: KeyEvent[] = [];
    
    for (const message of messages) {
      const content = message.content.toLowerCase();
      
      // 检测文件操作
      if (content.includes('created') || content.includes('modified')) {
        events.push({
          type: 'file_operation',
          description: this.extractActionDescription(message.content),
          timestamp: message.timestamp
        });
      }
      
      // 检测错误事件
      if (message.type === 'error') {
        events.push({
          type: 'error',
          description: message.content.substring(0, 100),
          timestamp: message.timestamp
        });
      }
      
      // 检测重要决策
      if (content.includes('decided') || content.includes('chosen')) {
        events.push({
          type: 'decision',
          description: this.extractDecisionDescription(message.content),
          timestamp: message.timestamp
        });
      }
    }
    
    return events.slice(-10); // 最多保留10个关键事件
  }
  
  private analyzeOperations(messages: Message[]): OperationStats {
    const stats: OperationStats = {
      fileOperations: 0,
      shellCommands: 0,
      apiCalls: 0,
      errors: 0,
      successes: 0
    };
    
    for (const message of messages) {
      const content = message.content.toLowerCase();
      
      if (content.includes('file') && (content.includes('read') || content.includes('write'))) {
        stats.fileOperations++;
      }
      
      if (message.type === 'tool_result' && content.includes('bash')) {
        stats.shellCommands++;
      }
      
      if (content.includes('api') || content.includes('http')) {
        stats.apiCalls++;
      }
      
      if (message.type === 'error') {
        stats.errors++;
      }
      
      if (content.includes('success') || content.includes('completed')) {
        stats.successes++;
      }
    }
    
    return stats;
  }
}
```


## 相关页面
- [[llm-上下文窗口压缩策略]] — 总览