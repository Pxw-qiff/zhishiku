# LLM上下文窗口压缩策略 — 完整实现流程

**摘要**：LLM上下文窗口压缩策略的完整实现流程部分。
**标签**：#LLM优化 #上下文管理 #内存优化 #压缩算法
**创建日期**：2026-04-09
**来源**：从 [[llm-上下文窗口压缩策略]] 拆分

---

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
    
    const timeSpan = this.boundaries[this.boundaries.length - 1].timestamp                     this.boundaries[0].timestamp;
    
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


## 相关页面
- [[llm-上下文窗口压缩策略]] — 总览