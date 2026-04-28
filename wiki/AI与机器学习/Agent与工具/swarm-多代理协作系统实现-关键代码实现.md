# Swarm多代理协作系统实现 — 关键代码实现

**摘要**：Swarm多代理协作系统实现的关键代码实现部分。
**标签**：#多Agent系统 #协作架构 #进程管理 #通信机制
**创建日期**：2026-04-09
**来源**：从 [[swarm-多代理协作系统实现]] 拆分

---

## 关键代码实现

### 任务分解和派发器

```typescript
class TaskDecomposer {
  async decomposeTask(
    task: string,
    context: TaskContext
  ): Promise<CollaborationPlan> {
    
    // 1. 使用AI分析任务复杂度
    const analysis = await this.analyzeTaskComplexity(task, context);
    
    if (analysis.complexity === 'simple') {
      // 简单任务，单Agent处理
      return {
        strategy: 'single_agent',
        tasks: [{ id: '1', description: task, assignedTo: 'leader' }]
      };
    }
    
    // 2. 复杂任务，生成分解计划
    const decomposition = await this.generateDecompositionPlan(task, context);
    
    // 3. 分析任务依赖关系
    const dependencies = this.analyzeDependencies(decomposition.subtasks);
    
    // 4. 确定并行执行策略
    const executionPlan = this.createExecutionPlan(decomposition.subtasks, dependencies);
    
    return {
      strategy: 'multi_agent',
      tasks: executionPlan.tasks,
      dependencies: executionPlan.dependencies,
      maxConcurrency: this.calculateOptimalConcurrency(executionPlan)
    };
  }
  
  private async analyzeTaskComplexity(
    task: string, 
    context: TaskContext
  ): Promise<TaskAnalysis> {
    
    const prompt = `
分析以下任务的复杂度和是否适合多Agent协作：

任务描述: ${task}
项目上下文: ${context.projectInfo}
可用资源: ${context.availableTools.join(', ')}

请分析：
1. 任务复杂度（simple/medium/complex）
2. 是否可以分解为并行子任务
3. 预估需要的Agent数量
4. 主要的技能需求

以JSON格式回答。
`;
    
    const response = await this.llmClient.complete({
      prompt,
      model: 'claude-3-sonnet-20240229',
      maxTokens: 500
    });
    
    return JSON.parse(response);
  }
  
  private calculateOptimalConcurrency(plan: ExecutionPlan): number {
    // 基于系统资源和任务特性计算最优并发数
    const systemCores = os.cpus().length;
    const taskCount = plan.tasks.length;
    const parallelTasks = this.countParallelizableTasks(plan);
    
    // 保守策略：不超过CPU核心数的一半，且不超过4个
    return Math.min(
      Math.floor(systemCores / 2),
      Math.min(parallelTasks, 4),
      taskCount
    );
  }
}
```

### 任务监控和结果汇总

```typescript
class TaskMonitor {
  private taskStatus = new Map<string, TaskStatus>();
  private resultCollector = new Map<string, TaskResult>();
  
  async monitorTaskExecution(plan: CollaborationPlan): Promise<CollaborationResult> {
    
    // 1. 初始化任务状态
    for (const task of plan.tasks) {
      this.taskStatus.set(task.id, {
        status: 'pending',
        startTime: null,
        endTime: null,
        errors: []
      });
    }
    
    // 2. 启动任务执行监控
    const executionPromises = plan.tasks.map(task => 
      this.executeTask(task, plan.dependencies)
    );
    
    // 3. 等待所有任务完成
    const results = await Promise.allSettled(executionPromises);
    
    // 4. 汇总结果
    return this.aggregateResults(results, plan);
  }
  
  private async executeTask(
    task: CollaborationTask,
    dependencies: Map<string, string[]>
  ): Promise<TaskResult> {
    
    // 1. 等待依赖任务完成
    const deps = dependencies.get(task.id) || [];
    await this.waitForDependencies(deps);
    
    // 2. 分配Agent执行任务
    const agent = await this.assignAgent(task);
    
    // 3. 开始执行
    this.updateTaskStatus(task.id, 'running');
    
    try {
      const result = await agent.executeTask(task);
      
      this.updateTaskStatus(task.id, 'completed');
      this.resultCollector.set(task.id, result);
      
      return result;
      
    } catch (error) {
      this.updateTaskStatus(task.id, 'failed', error);
      throw error;
    }
  }
  
  private async waitForDependencies(dependencyIds: string[]): Promise<void> {
    const checkInterval = 1000; // 1秒检查间隔
    
    while (true) {
      const allCompleted = dependencyIds.every(id => {
        const status = this.taskStatus.get(id);
        return status?.status === 'completed';
      });
      
      if (allCompleted) {
        break;
      }
      
      // 检查是否有依赖任务失败
      const failedDeps = dependencyIds.filter(id => {
        const status = this.taskStatus.get(id);
        return status?.status === 'failed';
      });
      
      if (failedDeps.length > 0) {
        throw new Error(`依赖任务失败: ${failedDeps.join(', ')}`);
      }
      
      await sleep(checkInterval);
    }
  }
  
  private aggregateResults(
    results: PromiseSettledResult<TaskResult>[],
    plan: CollaborationPlan
  ): CollaborationResult {
    
    const successful: TaskResult[] = [];
    const failed: TaskError[] = [];
    
    results.forEach((result, index) => {
      const task = plan.tasks[index];
      
      if (result.status === 'fulfilled') {
        successful.push(result.value);
      } else {
        failed.push({
          taskId: task.id,
          error: result.reason,
          task: task
        });
      }
    });
    
    return {
      totalTasks: plan.tasks.length,
      successful: successful.length,
      failed: failed.length,
      results: successful,
      errors: failed,
      executionTime: this.calculateTotalExecutionTime(),
      efficiency: this.calculateEfficiency(plan, results)
    };
  }
}
```


## 相关页面
- [[swarm-多代理协作系统实现]] — 总览