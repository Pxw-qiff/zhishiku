---
title: LLM上下文窗口压缩策略
category: 项目经验
direction: 系统优化案例
tech: LLM优化
project: Claude-Code
tags:
  - LLM优化
  - 上下文管理
  - 内存优化
  - 压缩算法
scenes:
  - LLM长对话上下文管理
  - Token成本优化
  - AI对话记忆压缩
pitfalls:
  - 压缩后对话连贯性丢失
  - 重要上下文被误删
created: 2026-04-09
updated: 2026-04-20
complexity: ⭐⭐
related:
  - type: 互补方案
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-会话持久化与上下文压缩闭环
    note: 本文总结通用的长对话压缩策略，对方给出 Hermes 在 preflight compression、Gateway hygiene、头中尾压缩和 session split 上的项目级闭环。
capabilities:
  - LLM长对话上下文管理
  - Token成本优化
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

## 完整实现流程

### 1. 上下文监控和触发机制

```typescript
class ContextMonitor {
  private messageHistory: Message[] = [];
  private currentTokenCount = 0;
  private compactionConfig: CompactionConfig;
  
  constructor(config: CompactionConfig) {
    this.compactionConfig = config;
  }
  
  async addMessage(message: Message): Promise<boolean> {
    // 1. 添加消息到历史
    this.messageHistory.push(message);
    
    // 2. 更新token计数
    const messageTokens = this.countTokens(message.content);
    this.currentTokenCount += messageTokens;
    
    // 3. 检查是否需要压缩
    const needsCompaction = this.shouldTriggerCompaction();
    
    if (needsCompaction) {
      await this.performCompaction();
      return true; // 表示发生了压缩
    }
    
    return false;
  }
  
  private shouldTriggerCompaction(): boolean {
    const trigger = this.compactionConfig.trigger;
    
    // Token数量检查
    if (this.currentTokenCount > trigger.tokenThreshold) {
      console.log(`Token数量超阈值: ${this.currentTokenCount}/${trigger.tokenThreshold}`);
      return true;
    }
    
    // 消息数量检查
    if (this.messageHistory.length > trigger.messageCountThreshold) {
      console.log(`消息数量超阈值: ${this.messageHistory.length}/${trigger.messageCountThreshold}`);
      return true;
    }
    
    // 内存使用检查
    const memoryUsage = this.calculateMemoryUsage();
    if (memoryUsage > trigger.memoryUsageThreshold) {
      console.log(`内存使用超阈值: ${memoryUsage}MB/${trigger.memoryUsageThreshold}MB`);
      return true;
    }
    
    return false;
  }
  
  private calculateMemoryUsage(): number {
    // 估算消息历史占用的内存（MB）
    const totalChars = this.messageHistory.reduce(
      (sum, msg) => sum + JSON.stringify(msg).length, 0
    );
    
    // 粗略估算：每个字符2字节，加上对象开销
    return (totalChars * 2 + this.messageHistory.length * 1024) / (1024 * 1024);
  }
  
  private countTokens(content: string): number {
    // 简化的token计算：平均每个token 4个字符
    return Math.ceil(content.length / 4);
  }
}
```

### 2. 消息重要性分析器

```typescript
class MessageImportanceAnalyzer {
  async analyzeMessage(message: Message, context: ConversationContext): Promise<MessageAnalysis> {
    const analysis: MessageAnalysis = {
      priority: MessagePriority.MEDIUM,
      score: 0.5,
      reasons: [],
      preserveReasons: []
    };
    
    // 1. 基于消息类型的基础评分
    analysis.score += this.getBaseScore(message.type);
    analysis.reasons.push(`基础类型评分: ${message.type}`);
    
    // 2. 基于内容的语义分析
    const semanticScore = await this.analyzeSemanticImportance(message.content);
    analysis.score += semanticScore;
    analysis.reasons.push(`语义重要性: ${semanticScore}`);
    
    // 3. 基于上下文相关性分析
    const contextScore = this.analyzeContextualRelevance(message, context);
    analysis.score += contextScore;
    analysis.reasons.push(`上下文相关性: ${contextScore}`);
    
    // 4. 基于时间衰减的调整
    const timeDecay = this.calculateTimeDecay(message.timestamp);
    analysis.score *= timeDecay;
    analysis.reasons.push(`时间衰减系数: ${timeDecay}`);
    
    // 5. 确定最终优先级
    analysis.priority = this.scoreToPriority(analysis.score);
    
    return analysis;
  }
  
  private getBaseScore(messageType: MessageType): number {
    const baseScores = {
      'system': 0.9,      // 系统消息很重要
      'user': 0.8,        // 用户输入很重要
      'assistant': 0.6,   // 助手回复中等重要
      'tool_result': 0.4, // 工具结果依情况而定
      'error': 0.9,       // 错误信息很重要
      'thinking': 0.2     // 思考过程不太重要
    };
    
    return baseScores[messageType] || 0.5;
  }
  
  private async analyzeSemanticImportance(content: string): Promise<number> {
    // 关键词匹配法（简化版）
    const importantKeywords = [
      'error', 'failed', 'success', 'complete',
      'install', 'create', 'delete', 'modify',
      'password', 'token', 'key', 'secret',
      'permission', 'access', 'denied'
    ];
    
    const urgentKeywords = [
      'critical', 'urgent', 'immediate',
      'crash', 'fatal', 'emergency'
    ];
    
    let score = 0;
    
    const lowerContent = content.toLowerCase();
    
    // 紧急关键词加分更多
    for (const keyword of urgentKeywords) {
      if (lowerContent.includes(keyword)) {
        score += 0.3;
      }
    }
    
    // 重要关键词加分
    for (const keyword of importantKeywords) {
      if (lowerContent.includes(keyword)) {
        score += 0.1;
      }
    }
    
    // 长内容降低重要性（可能是冗长的输出）
    if (content.length > 2000) {
      score -= 0.1;
    }
    
    // 代码块增加重要性
    if (content.includes('```')) {
      score += 0.1;
    }
    
    return Math.min(score, 0.5); // 限制最大贡献
  }
  
  private analyzeContextualRelevance(
    message: Message, 
    context: ConversationContext
  ): number {
    let score = 0;
    
    // 1. 检查是否回答了用户问题
    if (this.isAnswerToUserQuestion(message, context)) {
      score += 0.2;
    }
    
    // 2. 检查是否包含决策信息
    if (this.containsDecisionInformation(message)) {
      score += 0.15;
    }
    
    // 3. 检查是否被后续消息引用
    if (this.isReferencedByLaterMessages(message, context)) {
      score += 0.25;
    }
    
    // 4. 检查是否包含状态变更
    if (this.containsStateChange(message)) {
      score += 0.1;
    }
    
    return score;
  }
  
  private calculateTimeDecay(timestamp: number): number {
    const now = Date.now();
    const ageInHours = (now - timestamp) / (1000 * 60 * 60);
    
    // 指数衰减：24小时内保持100%，之后逐渐衰减
    if (ageInHours <= 24) {
      return 1.0;
    } else if (ageInHours <= 72) {
      return 0.8;
    } else if (ageInHours <= 168) { // 一周
      return 0.5;
    } else {
      return 0.2;
    }
  }
  
  private scoreToPriority(score: number): MessagePriority {
    if (score >= 0.8) return MessagePriority.CRITICAL;
    if (score >= 0.6) return MessagePriority.HIGH;
    if (score >= 0.4) return MessagePriority.MEDIUM;
    return MessagePriority.LOW;
  }
}
```

### 3. 智能压缩执行器

```typescript
class IntelligentCompactor {
  private analyzer = new MessageImportanceAnalyzer();
  
  async compactMessages(
    messages: Message[],
    config: CompactionConfig
  ): Promise<CompactionResult> {
    
    console.log(`开始压缩 ${messages.length} 条消息...`);
    
    // 1. 分析所有消息的重要性
    const analyses = await Promise.all(
      messages.map(msg => this.analyzer.analyzeMessage(msg, { messages }))
    );
    
    // 2. 根据策略选择压缩方法
    let compactedMessages: Message[];
    
    switch (config.strategy) {
      case 'sliding_window':
        compactedMessages = this.slidingWindowCompression(messages, config);
        break;
      case 'importance_based':
        compactedMessages = this.importanceBasedCompression(messages, analyses, config);
        break;
      case 'hybrid':
        compactedMessages = this.hybridCompression(messages, analyses, config);
        break;
      default:
        throw new Error(`未知的压缩策略: ${config.strategy}`);
    }
    
    // 3. 生成压缩摘要
    const summary = config.enableSummary 
      ? await this.generateCompressionSummary(messages, compactedMessages)
      : null;
    
    // 4. 计算压缩统计
    const stats = this.calculateCompressionStats(messages, compactedMessages);
    
    return {
      originalMessages: messages,
      compactedMessages,
      summary,
      stats,
      compressionBoundary: {
        timestamp: Date.now(),
        originalCount: messages.length,
        compactedCount: compactedMessages.length,
        strategy: config.strategy
      }
    };
  }
  
  private slidingWindowCompression(
    messages: Message[],
    config: CompactionConfig
  ): Message[] {
    
    const preserveCount = Math.min(
      config.preserveRecent,
      Math.ceil(messages.length * config.preserveRatio)
    );
    
    // 保留最近的消息
    return messages.slice(-preserveCount);
  }
  
  private importanceBasedCompression(
    messages: Message[],
    analyses: MessageAnalysis[],
    config: CompactionConfig
  ): Message[] {
    
    // 1. 按重要性排序
    const messageWithAnalysis = messages.map((msg, index) => ({
      message: msg,
      analysis: analyses[index],
      originalIndex: index
    }));
    
    messageWithAnalysis.sort((a, b) => b.analysis.score - a.analysis.score);
    
    // 2. 计算保留数量
    const targetCount = Math.ceil(messages.length * config.preserveRatio);
    
    // 3. 选择最重要的消息
    const selectedMessages = messageWithAnalysis
      .slice(0, targetCount)
      .sort((a, b) => a.originalIndex - b.originalIndex) // 恢复时间顺序
      .map(item => item.message);
    
    return selectedMessages;
  }
  
  private hybridCompression(
    messages: Message[],
    analyses: MessageAnalysis[],
    config: CompactionConfig
  ): Message[] {
    
    // 1. 保证最近的消息（滑动窗口）
    const recentCount = Math.min(config.preserveRecent, messages.length);
    const recentMessages = messages.slice(-recentCount);
    
    // 2. 从历史消息中选择重要消息
    const historicalMessages = messages.slice(0, -recentCount);
    const historicalAnalyses = analyses.slice(0, -recentCount);
    
    if (historicalMessages.length === 0) {
      return recentMessages;
    }
    
    // 3. 基于重要性选择历史消息
    const historicalWithAnalysis = historicalMessages.map((msg, index) => ({
      message: msg,
      analysis: historicalAnalyses[index],
      originalIndex: index
    }));
    
    // 4. 选择高重要性的历史消息
    const importantHistorical = historicalWithAnalysis
      .filter(item => item.analysis.priority !== MessagePriority.LOW)
      .sort((a, b) => b.analysis.score - a.analysis.score)
      .slice(0, Math.ceil(historicalMessages.length * 0.3)) // 保留30%的历史消息
      .sort((a, b) => a.originalIndex - b.originalIndex)
      .map(item => item.message);
    
    return [...importantHistorical, ...recentMessages];
  }
  
  private async generateCompressionSummary(
    originalMessages: Message[],
    compactedMessages: Message[]
  ): Promise<string> {
    
    // 找出被压缩掉的消息
    const compressedMessageIds = new Set(compactedMessages.map(m => m.id));
    const removedMessages = originalMessages.filter(m => !compressedMessageIds.has(m.id));
    
    if (removedMessages.length === 0) {
      return '无消息被压缩';
    }
    
    // 统计被压缩消息的类型
    const typeStats = removedMessages.reduce((stats, msg) => {
      stats[msg.type] = (stats[msg.type] || 0) + 1;
      return stats;
    }, {} as Record<string, number>);
    
    // 生成简要摘要
    const summaryParts = [
      `压缩了 ${removedMessages.length} 条消息`,
      Object.entries(typeStats).map(([type, count]) => `${type}: ${count}条`).join(', ')
    ];
    
    // 尝试提取关键信息
    const keyInformation = this.extractKeyInformation(removedMessages);
    if (keyInformation.length > 0) {
      summaryParts.push(`关键信息: ${keyInformation.join('; ')}`);
    }
    
    return summaryParts.join(' | ');
  }
  
  private extractKeyInformation(messages: Message[]): string[] {
    const keyInfo: string[] = [];
    
    for (const message of messages) {
      // 提取错误信息
      if (message.type === 'error') {
        keyInfo.push(`错误: ${message.content.substring(0, 50)}...`);
      }
      
      // 提取成功操作
      if (message.content.toLowerCase().includes('success')) {
        keyInfo.push(`成功操作: ${this.extractActionFromMessage(message)}`);
      }
      
      // 提取重要决策
      if (message.type === 'user' && message.content.length < 100) {
        keyInfo.push(`用户指令: ${message.content}`);
      }
    }
    
    return keyInfo.slice(0, 3); // 最多3条关键信息
  }
  
  private calculateCompressionStats(
    original: Message[],
    compacted: Message[]
  ): CompressionStats {
    
    const originalTokens = original.reduce(
      (sum, msg) => sum + this.countTokens(msg.content), 0
    );
    
    const compactedTokens = compacted.reduce(
      (sum, msg) => sum + this.countTokens(msg.content), 0
    );
    
    return {
      originalCount: original.length,
      compactedCount: compacted.length,
      messageReduction: 1 - (compacted.length / original.length),
      originalTokens,
      compactedTokens,
      tokenReduction: 1 - (compactedTokens / originalTokens),
      compressionRatio: original.length / compacted.length,
      memorySavingMB: this.calculateMemorySaving(original, compacted)
    };
  }
  
  private countTokens(content: string): number {
    return Math.ceil(content.length / 4);
  }
  
  private calculateMemorySaving(original: Message[], compacted: Message[]): number {
    const originalSize = JSON.stringify(original).length;
    const compactedSize = JSON.stringify(compacted).length;
    
    return (originalSize - compactedSize) / (1024 * 1024); // MB
  }
}
```

### 4. 压缩边界管理

```typescript
class CompressionBoundaryManager {
  private boundaries: CompressionBoundary[] = [];
  
  async addCompressionBoundary(
    boundary: CompressionBoundary,
    summary?: string
  ): Promise<void> {
    
    // 1. 记录压缩边界
    this.boundaries.push(boundary);
    
    // 2. 在消息流中插入边界标记
    const boundaryMessage: Message = {
      id: `boundary-${boundary.timestamp}`,
      type: 'system',
      subtype: 'compression_boundary',
      content: this.formatBoundaryMessage(boundary, summary),
      timestamp: boundary.timestamp,
      metadata: {
        boundary,
        summary
      }
    };
    
    // 3. 持久化边界信息
    await this.persistBoundary(boundary, summary);
    
    console.log(`压缩边界已创建: ${boundary.originalCount} → ${boundary.compactedCount} 条消息`);
  }
  
  private formatBoundaryMessage(
    boundary: CompressionBoundary,
    summary?: string
  ): string {
    
    const reductionPercentage = Math.round(
      (1 - boundary.compactedCount / boundary.originalCount) * 100
    );
    
    let message = `🗜️ 上下文已压缩 (${boundary.strategy}策略)\n`;
    message += `📊 ${boundary.originalCount} → ${boundary.compactedCount} 条消息 (减少${reductionPercentage}%)\n`;
    message += `🕒 ${new Date(boundary.timestamp).toLocaleString()}`;
    
    if (summary) {
      message += `\n📝 ${summary}`;
    }
    
    return message;
  }
  
  async getCompressionHistory(): Promise<CompressionBoundary[]> {
    return this.boundaries.slice(); // 返回副本
  }
  
  async getCompressionStats(): Promise<CompressionStats> {
    if (this.boundaries.length === 0) {
      return this.createEmptyStats();
    }
    
    const totalOriginal = this.boundaries.reduce(
      (sum, b) => sum + b.originalCount, 0
    );
    
    const totalCompacted = this.boundaries.reduce(
      (sum, b) => sum + b.compactedCount, 0
    );
    
    const avgReduction = this.boundaries.reduce(
      (sum, b) => sum + (1 - b.compactedCount / b.originalCount), 0
    ) / this.boundaries.length;
    
    return {
      totalCompressions: this.boundaries.length,
      totalOriginalMessages: totalOriginal,
      totalCompactedMessages: totalCompacted,
      averageReduction: avgReduction,
      compressionFrequency: this.calculateCompressionFrequency(),
      lastCompressionTime: Math.max(...this.boundaries.map(b => b.timestamp))
    };
  }
  
  private calculateCompressionFrequency(): number {
    if (this.boundaries.length < 2) return 0;
    
    const timeSpan = this.boundaries[this.boundaries.length - 1].timestamp - 
                    this.boundaries[0].timestamp;
    
    return this.boundaries.length / (timeSpan / (1000 * 60 * 60)); // 次/小时
  }
  
  private async persistBoundary(
    boundary: CompressionBoundary,
    summary?: string
  ): Promise<void> {
    
    // 持久化到本地文件（简化实现）
    const boundaryData = {
      boundary,
      summary,
      timestamp: Date.now()
    };
    
    // 实际项目中可能存储到数据库或文件
    console.log('压缩边界已持久化:', boundaryData);
  }
}
```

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

## 遇到的问题与解决过程

### 问题1：压缩后对话连贯性丢失

**现象**：用户在压缩后询问之前讨论的内容时，AI无法正确回应，出现上下文断裂。

**排查过程**：
1. 发现重要性评分算法过于简化，遗漏了关键的上下文信息
2. 压缩策略没有考虑消息间的依赖关系
3. 缺乏对话主线的识别和保护机制

**解决方案**：
```typescript
class ContextContinuityPreserver {
  private conversationThreads = new Map<string, ConversationThread>();
  
  async preserveContextContinuity(
    messages: Message[],
    compressionPlan: CompressionPlan
  ): Promise<Message[]> {
    
    // 1. 识别对话主线
    const threads = await this.identifyConversationThreads(messages);
    
    // 2. 为每个主线确保关键节点保留
    const protectedMessages = new Set<string>();
    
    for (const thread of threads) {
      const keyNodes = this.identifyKeyNodesInThread(thread, messages);
      keyNodes.forEach(nodeId => protectedMessages.add(nodeId));
    }
    
    // 3. 调整压缩计划，保护关键消息
    const adjustedPlan = this.adjustCompressionPlan(
      compressionPlan,
      protectedMessages
    );
    
    return this.applyAdjustedPlan(messages, adjustedPlan);
  }
  
  private async identifyConversationThreads(messages: Message[]): Promise<ConversationThread[]> {
    const threads: ConversationThread[] = [];
    let currentThread: ConversationThread | null = null;
    
    for (const message of messages) {
      // 检测新主题开始的信号
      if (this.isNewTopicStart(message)) {
        if (currentThread) {
          threads.push(currentThread);
        }
        
        currentThread = {
          id: `thread-${threads.length}`,
          startMessageId: message.id,
          topic: this.extractTopic(message),
          messageIds: [message.id]
        };
      } else if (currentThread) {
        currentThread.messageIds.push(message.id);
      }
    }
    
    if (currentThread) {
      threads.push(currentThread);
    }
    
    return threads;
  }
  
  private identifyKeyNodesInThread(
    thread: ConversationThread,
    allMessages: Message[]
  ): string[] {
    
    const threadMessages = allMessages.filter(msg => 
      thread.messageIds.includes(msg.id)
    );
    
    const keyNodes: string[] = [];
    
    // 保留主题开始消息
    keyNodes.push(thread.startMessageId);
    
    // 保留问题和答案对
    for (let i = 0; i < threadMessages.length - 1; i++) {
      const current = threadMessages[i];
      const next = threadMessages[i + 1];
      
      if (current.type === 'user' && next.type === 'assistant') {
        keyNodes.push(current.id, next.id);
      }
    }
    
    // 保留重要决策点
    const decisionMessages = threadMessages.filter(msg => 
      this.isDecisionMessage(msg)
    );
    
    decisionMessages.forEach(msg => keyNodes.push(msg.id));
    
    return keyNodes;
  }
  
  private isNewTopicStart(message: Message): boolean {
    if (message.type !== 'user') return false;
    
    const content = message.content.toLowerCase();
    
    // 检测主题转换信号词
    const topicStarters = [
      'now let\'s', 'next', 'another question',
      '现在让我们', '下面', '另一个问题',
      'by the way', '顺便问一下'
    ];
    
    return topicStarters.some(starter => content.includes(starter));
  }
}
```

### 问题2：压缩算法性能瓶颈

**现象**：在消息量很大时（>1000条），压缩过程耗时过长，影响用户体验。

**根因分析**：
- 重要性分析算法复杂度过高，每条消息都需要深度分析
- 没有使用并行处理和缓存机制
- 语义分析过于复杂，不适合实时处理

**解决方案**：
```typescript
class HighPerformanceCompactor {
  private analysisCache = new LRUCache<string, MessageAnalysis>(1000);
  private batchProcessor = new BatchProcessor({ 
    batchSize: 50, 
    maxConcurrency: 4 
  });
  
  async compactMessagesOptimized(
    messages: Message[],
    config: CompactionConfig
  ): Promise<CompactionResult> {
    
    // 1. 快速预筛选，减少需要详细分析的消息数量
    const candidates = this.prefilterMessages(messages);
    
    // 2. 批量并行分析
    const analyses = await this.batchProcessor.process(
      candidates,
      async (batch) => this.analyzeBatch(batch)
    );
    
    // 3. 使用快速启发式算法进行压缩
    const result = this.fastCompressionAlgorithm(messages, analyses, config);
    
    return result;
  }
  
  private prefilterMessages(messages: Message[]): Message[] {
    // 快速规则过滤，减少需要深度分析的消息
    return messages.filter(msg => {
      // 总是保留系统消息和错误消息
      if (msg.type === 'system' || msg.type === 'error') {
        return true;
      }
      
      // 过滤掉明显不重要的消息
      if (msg.type === 'tool_result' && msg.content.length > 10000) {
        return false; // 过长的工具输出通常不重要
      }
      
      // 过滤掉重复的状态消息
      if (this.isRepetitiveStatusMessage(msg)) {
        return false;
      }
      
      return true;
    });
  }
  
  private async analyzeBatch(batch: Message[]): Promise<MessageAnalysis[]> {
    const promises = batch.map(async (msg) => {
      // 检查缓存
      const cacheKey = this.generateCacheKey(msg);
      const cached = this.analysisCache.get(cacheKey);
      
      if (cached) {
        return cached;
      }
      
      // 执行快速分析
      const analysis = await this.fastAnalyzeMessage(msg);
      this.analysisCache.set(cacheKey, analysis);
      
      return analysis;
    });
    
    return Promise.all(promises);
  }
  
  private fastAnalyzeMessage(message: Message): MessageAnalysis {
    // 简化的快速分析算法
    let score = this.getBaseScore(message.type);
    
    // 快速关键词检测
    score += this.quickKeywordScore(message.content);
    
    // 长度惩罚
    if (message.content.length > 5000) {
      score -= 0.2;
    }
    
    // 时间衰减
    score *= this.quickTimeDecay(message.timestamp);
    
    return {
      priority: this.scoreToPriority(score),
      score,
      reasons: ['快速分析'],
      preserveReasons: []
    };
  }
  
  private fastCompressionAlgorithm(
    messages: Message[],
    analyses: MessageAnalysis[],
    config: CompactionConfig
  ): CompactionResult {
    
    // 使用简单高效的算法
    const messageScores = messages.map((msg, index) => ({
      message: msg,
      score: analyses[index]?.score || 0.5,
      index
    }));
    
    // 按分数排序
    messageScores.sort((a, b) => b.score - a.score);
    
    // 选择top-k消息
    const targetCount = Math.ceil(messages.length * config.preserveRatio);
    const selectedMessages = messageScores
      .slice(0, targetCount)
      .sort((a, b) => a.index - b.index) // 恢复原始顺序
      .map(item => item.message);
    
    return {
      originalMessages: messages,
      compactedMessages: selectedMessages,
      summary: null, // 跳过摘要生成以提高性能
      stats: this.calculateCompressionStats(messages, selectedMessages),
      compressionBoundary: {
        timestamp: Date.now(),
        originalCount: messages.length,
        compactedCount: selectedMessages.length,
        strategy: 'fast_' + config.strategy
      }
    };
  }
}
```

### 问题3：用户对压缩过程缺乏感知

**现象**：用户不知道何时发生了压缩，也不了解压缩的影响，导致困惑。

**解决方案**：增强用户体验和透明度
```typescript
class CompressionUserExperience {
  async showCompressionNotification(
    result: CompactionResult,
    config: CompactionConfig
  ): Promise<void> {
    
    // 1. 显示压缩进度
    console.log('🗜️  正在优化对话历史...');
    
    const stats = result.stats;
    const savingInfo = this.formatSavingInfo(stats);
    
    // 2. 显示压缩结果
    console.log(`
✅ 对话历史已优化完成

📊 压缩统计:
   • 消息数量: ${stats.originalCount} → ${stats.compactedCount}
   • Token节省: ${Math.round(stats.tokenReduction * 100)}%
   • 内存节省: ${stats.memorySavingMB.toFixed(1)} MB
   
${savingInfo}

💡 您可以随时输入 '/compression-stats' 查看详细统计
`);
  }
  
  async showCompressionPreview(
    messages: Message[],
    plannedCompression: CompressionPlan
  ): Promise<boolean> {
    
    console.log(`
🔍 压缩预览

即将压缩 ${plannedCompression.messagesToRemove.length} 条消息:
`);
    
    // 显示将要被移除的消息摘要
    const preview = this.generateRemovalPreview(plannedCompression.messagesToRemove);
    console.log(preview);
    
    // 询问用户确认
    const confirmed = await this.askUserConfirmation();
    return confirmed;
  }
  
  private formatSavingInfo(stats: CompressionStats): string {
    const tokenSaving = stats.originalTokens - stats.compactedTokens;
    const estimatedCostSaving = tokenSaving * 0.00001; // 假设每token $0.00001
    
    return `💰 预计节省: ~$${estimatedCostSaving.toFixed(3)} (基于token使用)`;
  }
  
  private generateRemovalPreview(messages: Message[]): string {
    const typeGroups = messages.reduce((groups, msg) => {
      groups[msg.type] = (groups[msg.type] || 0) + 1;
      return groups;
    }, {} as Record<string, number>);
    
    let preview = '';
    for (const [type, count] of Object.entries(typeGroups)) {
      preview += `   • ${type}: ${count} 条\n`;
    }
    
    // 显示一些具体的消息示例
    const samples = messages.slice(0, 3);
    if (samples.length > 0) {
      preview += '\n📝 示例消息:\n';
      samples.forEach((msg, index) => {
        const truncated = msg.content.substring(0, 60) + '...';
        preview += `   ${index + 1}. [${msg.type}] ${truncated}\n`;
      });
    }
    
    return preview;
  }
}
```

## 可复用经验

### 1. 分层压缩策略设计

**核心原则**：
- **时间维度**：最近的消息优先保留
- **重要性维度**：高价值消息优先保留  
- **类型维度**：关键消息类型（错误、决策）优先保留
- **上下文维度**：保持对话主线的连贯性

### 2. 自适应阈值管理

```typescript
interface AdaptiveThresholds {
  // 基于系统资源自适应
  memoryBasedAdjustment: (available: number, used: number) => number;
  
  // 基于用户行为模式自适应  
  behaviorBasedAdjustment: (sessionLength: number, frequency: number) => number;
  
  // 基于成本控制自适应
  costBasedAdjustment: (budget: number, currentCost: number) => number;
}
```

### 3. 性能优化策略

**关键技巧**：
- **预筛选机制**：快速过滤明显不重要的消息
- **批量处理**：并行分析多条消息
- **缓存机制**：避免重复分析相同内容
- **增量压缩**：只压缩新增的部分

### 4. 用户体验设计

**透明度原则**：
- **压缩预告**：提前告知用户即将进行压缩
- **过程可见**：显示压缩进度和统计信息
- **结果反馈**：展示压缩带来的具体收益
- **控制权限**：允许用户调整压缩策略

## 适用场景

### 直接适用场景

- **长会话AI助手**：ChatGPT类应用、代码助手、客服机器人
- **文档处理系统**：长文档摘要、会议记录整理
- **实时通信系统**：聊天记录管理、消息归档
- **数据流处理**：日志压缩、事件流优化

### 需要适配的场景

- **多模态内容**：图片、音频、视频的压缩策略
- **实时流式**：边接收边压缩的流式处理
- **分布式环境**：跨节点的上下文同步和压缩
- **离线处理**：批量历史数据的压缩优化

### 技术栈要求

- **自然语言处理**：文本分析、关键词提取、主题建模
- **算法设计**：排序算法、优化算法、启发式算法
- **性能优化**：并发处理、内存管理、缓存设计
- **用户体验**：进度反馈、交互设计、可视化展示
