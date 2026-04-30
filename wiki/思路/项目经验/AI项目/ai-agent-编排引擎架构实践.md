---
title: AI Agent编排引擎架构实践
category: 项目经验
direction: AI项目
project: PPT-AI-Bot
tags:
  - Agent编排
  - 状态机
  - 业务流程
  - 错误处理
  - WebSocket
scenes:
  - 多个AI Agent协同完成复杂任务
  - AI处理流程灵活编排调度
  - 不同阶段AI任务的状态路由
pitfalls:
  - Agent初始化开销大响应慢
  - 长时间任务刷新后状态混乱
  - 用户修改需求后状态回退异常
created: 2026-04-09
complexity: ⭐⭐⭐⭐
capabilities:
  - WebSocket实时通信与连接管理
---
## 业务背景

AI驱动的PPT生成任务需要多个专门化Agent协作：需求分析→搜索资料→生成大纲→内容创作→视觉方案→PPTX导出。每个Agent都有独立的AI推理逻辑，但整体流程需要严格的状态控制和数据传递。

**核心挑战：**
- 如何根据项目当前状态，精确路由到对应的Agent？
- 如何处理用户在任意阶段的反馈修改？
- 如何在长时间任务中支持中断、恢复、重试？
- 如何确保Agent间的数据一致性和错误隔离？

**业务约束：**
- 用户可以在需求确认、大纲审核等关键节点要求修改
- 支持单页编辑模式（跳过完整流程直接生成特定页面）
- 需要实时向前端推送各阶段的处理进度
- 必须处理AI调用失败、网络中断等异常情况

## 业务规则与数据设计

### 核心业务规则

1. **状态驱动路由**：根据项目status字段决定调用哪个Agent
2. **用户确认机制**：关键阶段必须等待用户确认才能继续
3. **数据向后兼容**：Agent升级时不能影响进行中的项目
4. **错误状态回滚**：异常时自动回滚到上一个稳定状态

### 项目状态枚举设计

```python
PROJECT_STATUS = {
    "INIT": "初始化",
    "ANALYZING": "需求分析中", 
    "CONFIRMING": "需求待确认",
    "SEARCHING": "搜索资料中",
    "OUTLINING": "大纲生成中",
    "OUTLINE_REVIEW": "大纲待审核",
    "DESIGNING": "模板设计中",
    "GENERATING": "内容生成中", 
    "EDITING": "编辑完善中",
    "COMPLETED": "已完成"
}
```

### Agent依赖关系数据结构

```python
# 每个Agent的输入输出接口定义
AGENT_INTERFACES = {
    "requirement": {
        "input": ["user_message", "reference_files"],
        "output": ["requirement_data"],
        "next_status": "CONFIRMING"
    },
    "search": {
        "input": ["requirement_data"],
        "output": ["search_materials"], 
        "next_status": "OUTLINING"
    },
    "outline": {
        "input": ["requirement_data", "search_materials"],
        "output": ["outline_data"],
        "next_status": "OUTLINE_REVIEW"
    }
    # ... 其他Agent配置
}
```

## 完整实现流程

### 1. 编排引擎初始化

```mermaid
graph TB
    A[OrchestrationService初始化] --> B[注入AsyncSession]
    B --> C[初始化AI模型服务]
    C --> D[创建各专门化Agent实例]
    D --> E[配置Agent间依赖关系]
    E --> F[准备就绪，等待消息]
```

**关键代码逻辑：**
- 通过依赖注入获得数据库Session，确保事务一致性
- 统一初始化AIModelService，支持用户选择不同模型
- 预先创建所有Agent实例，避免运行时初始化开销

### 2. 消息路由与状态转换

```mermaid
graph LR
    A[接收用户消息] --> B{检查项目状态}
    B -->|INIT/ANALYZING| C[需求分析Agent]
    B -->|CONFIRMING| D[需求修正Agent]  
    B -->|OUTLINE_REVIEW| E[大纲修正Agent]
    B -->|EDITING| F[内容编辑Agent]
    C --> G[更新项目状态]
    D --> G
    E --> G  
    F --> G
    G --> H[推送结果到前端]
```

**核心路由代码：**

```python
async def process_message(self, project_id: str, message: str, ws_manager=None):
    project = await self.project_service.get_project(project_id)
    status = project.status
    
    # 应用用户选择的AI模型
    self._apply_user_model(project)
    
    if status in ("INIT", "ANALYZING"):
        # 单页编辑模式特殊处理
        if project.project_type == "edit":
            await self._handle_single_edit_generate(project_id, project, message, ws_manager)
            return
        
        # 标准需求分析流程
        await self.project_service.update_status(project_id, "ANALYZING")
        requirement = await self.requirement_agent.analyze(message)
        await self.project_service.update_requirement(project_id, requirement)
        
        if ws_manager:
            await ws_manager.send_to_project(project_id, {
                "event": "requirement:parsed",
                "data": requirement,
            })
        await self.project_service.update_status(project_id, "CONFIRMING")
```

### 3. Pipeline执行与Agent协作

```mermaid
sequenceDiagram
    participant U as 用户
    participant O as OrchestrationService  
    participant S as SearchAgent
    participant OA as OutlineAgent
    participant C as ContentAgent
    participant DB as Database
    
    U->>O: 确认需求
    O->>S: 启动搜索Pipeline
    S->>DB: 保存搜索结果
    O->>OA: 传递需求+资料
    OA->>DB: 保存大纲数据
    O->>U: 推送大纲待确认
    U->>O: 确认大纲
    O->>C: 启动内容生成
    C->>DB: 逐页保存内容
    O->>U: 推送最终结果
```

**Pipeline启动代码：**

```python
async def start_pipeline(self, project_id: str, ws_manager=None):
    """启动搜索+大纲生成Pipeline"""
    project = await self.project_service.get_project(project_id)
    requirement = project.requirement
    
    # 步骤1：搜索资料
    await self.project_service.update_status(project_id, "SEARCHING")
    search_materials = []
    
    if requirement.get("webSearch", False):
        await ws_manager.send_to_project(project_id, {"event": "search:started"})
        search_materials = await self.search_service.search_all(requirement, ws_manager, project_id)
    
    # 步骤2：生成大纲
    await self.project_service.update_status(project_id, "OUTLINING")
    await ws_manager.send_to_project(project_id, {"event": "outline:generating"})
    
    outline = await self.outline_agent.generate(requirement, search_materials)
    await self.project_service.update_outline(project_id, outline)
    await self.project_service.update_status(project_id, "OUTLINE_REVIEW")
    
    await ws_manager.send_to_project(project_id, {
        "event": "outline:generated", 
        "data": outline
    })
```

### 4. 用户模型选择与动态配置

**业务规则：** 用户可以在前端选择不同的AI模型，编排引擎需要动态应用

```python
def _apply_user_model(self, project):
    """从项目需求配置中读取用户选择的模型，设置到AIModelService实例上"""
    requirement = project.requirement or {}
    user_model = requirement.get("userModel")
    if user_model:
        self.ai_model.user_model = user_model
        logger.info(f"应用用户选择的模型: project_id={project.id}, model={user_model}")
    else:
        self.ai_model.user_model = None
```

**数据流向：** 前端用户选择 → 保存到requirement.userModel → 编排引擎读取 → 设置到AIModelService → 所有Agent共享

## 关键代码实现

### 编排引擎核心类结构

```python
class OrchestrationService:
    """根据项目状态驱动各Agent协作的编排引擎"""
    
    def __init__(self, db: AsyncSession):
        self.db = db
        self.project_service = ProjectService(db)
        self.ai_model = AIModelService()
        self.cache = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
        self.prompt_service = PromptService(db, self.cache)
        
        # 初始化各Agent实例
        self.requirement_agent = RequirementAnalysisAgent(self.ai_model, self.prompt_service)
        self.search_agent = SearchPlanAgent(self.ai_model, self.prompt_service) 
        self.outline_agent = OutlineGenerationAgent(self.ai_model, self.prompt_service)
        self.content_agent = ContentGenerationAgent(self.ai_model, self.prompt_service)
        self.template_matcher = TemplateMatcherService(db)
        self.search_service = SearchService(self.search_agent)
```

### 错误处理与状态回滚机制

```python
async def _handle_pipeline_error(self, project_id: str, error: Exception, rollback_status: str):
    """Pipeline执行异常时的错误处理和状态回滚"""
    try:
        # 回滚到上一个稳定状态
        await self.project_service.update_status(project_id, rollback_status)
        logger.error(f"Pipeline异常，已回滚状态: project={project_id}, error={error}")
        
        # 向前端推送错误信息和重试建议
        if ws_manager:
            await ws_manager.send_to_project(project_id, {
                "event": "error",
                "data": {
                    "message": f"处理异常: {str(error)}",
                    "retryAction": "retry:pipeline", 
                    "retryLabel": "重新开始"
                }
            })
    except Exception as rollback_error:
        logger.critical(f"状态回滚失败: {rollback_error}")
```

### 单页编辑模式的特殊处理

```python
async def _handle_single_edit_generate(self, project_id: str, project: dict, message: str, ws_manager):
    """单页编辑模式：跳过完整流程，直接生成单页内容"""
    await self.project_service.update_status(project_id, "GENERATING")
    
    # 构造简化的大纲结构
    mock_outline = {
        "outline": [{
            "pageIndex": 0,
            "type": "content_text", 
            "title": "编辑页面",
            "bulletPoints": []
        }]
    }
    
    # 直接调用内容生成Agent
    pages = await self.content_agent.generate_all_pages(
        project_id, mock_outline, {}, [], ws_manager, []
    )
    
    await self.project_service.update_pages_data(project_id, pages)
    await self.project_service.update_status(project_id, "COMPLETED")
```

## 实时推送策略

- **中间结果推送**：每完成一个阶段（需求分析、大纲、单页内容），立即通过WebSocket推送
- **进度回调**：搜索服务支持 `progress_callback`，每完成一个查询就通知前端
- **消息自动持久化**：关键事件在推送的同时写入数据库聊天记录

## 遇到的问题与解决过程

### 问题1：Agent初始化开销过大

**现象：** 每次用户消息都重新创建Agent实例，导致响应延迟达到2-3秒

**排查过程：**
1. 通过日志发现AIModelService初始化占用大量时间
2. PromptService每次都要从数据库重新加载提示词模板
3. 各Agent初始化时重复创建相同的依赖对象

**解决方案：**
- 在OrchestrationService构造函数中预创建所有Agent实例
- 引入Redis缓存层缓存提示词模板，避免重复数据库查询
- 使用单例模式管理AIModelService，支持运行时切换模型

### 问题2：长时间任务的状态一致性

**现象：** 用户在大纲生成过程中刷新页面，再次进入时状态混乱

**根因分析：**
- 前端页面刷新时WebSocket连接断开，但后台任务仍在执行
- 数据库状态更新和WebSocket消息推送不原子
- 没有考虑"处理中"状态的恢复机制

**解决方案：**
```python
# 增加状态检查和自动恢复逻辑
async def handle_reconnect(self, project_id: str, ws_manager):
    """WebSocket重连时检查项目状态，决定是否需要恢复任务"""
    project = await self.project_service.get_project(project_id)
    
    if project.status in ("ANALYZING", "SEARCHING", "OUTLINING", "GENERATING"):
        # 检查任务是否真的在执行中（通过Redis标记）
        is_running = await self.cache.get(f"task_running:{project_id}")
        if not is_running:
            # 任务可能因为服务重启等原因中断，尝试恢复
            logger.warning(f"检测到中断任务，尝试恢复: {project_id}")
            await self._resume_interrupted_task(project_id, ws_manager)
```

### 问题3：用户反馈处理的状态混乱

**现象：** 用户在需求确认阶段提出修改，但系统仍然按原需求继续执行

**根因：** 
- 状态转换逻辑没有考虑"回退"场景
- 用户修改意见和原需求的合并策略不清晰
- 缺少"修改中"的中间状态

**解决方案：**
```python
# 增加需求修正的专门处理逻辑
elif status == "CONFIRMING":
    logger.info(f"需求修改: project_id={project_id}, 用户补充需求")
    await self.project_service.update_status(project_id, "ANALYZING")
    
    # 合并原需求和用户补充
    old_req = project.requirement or {}
    old_topic = old_req.get("topic", "")
    combined = f"原始需求：{old_topic}\n用户补充/修改：{message}" if old_topic else message
    
    # 重新分析但保留用户配置
    requirement = await self.requirement_agent.analyze(combined)
    for key in ("webSearch", "userModel"):
        if key in old_req:
            requirement[key] = old_req[key]
    
    await self.project_service.update_requirement(project_id, requirement)
```

## 可复用经验

### 1. 状态驱动的编排模式

**适用场景：** 任何需要多步骤AI处理的复杂业务流程

**核心原则：**
- 每个处理阶段对应一个明确的状态枚举
- 根据当前状态精确路由到对应的处理逻辑
- 状态转换必须是原子操作，避免中间状态
- 设计回滚机制，异常时能恢复到上一个稳定状态

**复用模板：**
```python
class WorkflowOrchestrator:
    STATUS_HANDLERS = {
        "STEP_1": "_handle_step_1",
        "STEP_2": "_handle_step_2", 
        # ... 其他步骤
    }
    
    async def process(self, task_id: str, input_data: dict):
        task = await self.get_task(task_id)
        handler_name = self.STATUS_HANDLERS[task.status]
        handler = getattr(self, handler_name)
        await handler(task_id, input_data)
```

### 2. Agent依赖注入模式

**核心思想：** 通过构造函数注入共享依赖，避免重复创建

```python
# 共享依赖的统一管理
class SharedServices:
    def __init__(self, db_session):
        self.ai_model = AIModelService()
        self.prompt_service = PromptService(db_session)
        self.cache = RedisService()

class AgentFactory:
    def __init__(self, shared_services):
        self.services = shared_services
        
    def create_agents(self):
        return {
            "requirement": RequirementAgent(self.services.ai_model, self.services.prompt_service),
            "content": ContentAgent(self.services.ai_model, self.services.prompt_service),
            # ... 其他Agent
        }
```

### 3. 用户配置的动态应用机制

**问题：** 如何让用户的运行时配置（如选择AI模型）影响所有下游Agent？

**解决方案：** 在编排引擎层统一读取配置，设置到共享服务上

```python
def _apply_user_config(self, project):
    """从项目配置中读取用户设置，应用到共享服务"""
    config = project.config or {}
    
    # AI模型选择
    if user_model := config.get("userModel"):
        self.ai_model.user_model = user_model
        
    # 其他配置项...
    if custom_prompt := config.get("customPrompt"):
        self.prompt_service.set_custom_prompt(custom_prompt)
```

## 适用场景

### 完全适用的场景

1. **多步骤AI处理流程**
   - 文档生成：需求分析→大纲→内容→格式化
   - 视频制作：脚本→素材→剪辑→后期
   - 代码生成：需求→设计→编码→测试

2. **需要用户参与确认的AI任务**
   - 设计类工具：每个阶段都需要用户反馈
   - 内容创作：大纲、初稿、终稿的逐步确认
   - 数据分析：清洗→建模→可视化的分阶段处理

3. **长时间运行的复杂任务**
   - 需要支持中断、恢复、重试
   - 用户可能在任意时刻修改需求
   - 需要实时进度反馈

### 不太适用的场景

1. **简单的单次AI调用**：过度设计，增加复杂性
2. **完全自动化的批处理任务**：不需要用户交互和状态管理
3. **强实时性要求的场景**：状态检查和数据库操作会增加延迟

### 4. 大纲分批生成策略

页数超过15页时自动切换为分批生成策略，避免单次AI调用输出过长截断。

### 5. 即时取消机制

全局内存字典 `_generation_stop_flags` 实现即时取消，比Redis轮询更快。每次生成循环前检查标志位，用户点击取消后下一个循环立即退出。

### 扩展建议

1. **引入工作流引擎**：对于更复杂的流程，可以考虑集成Temporal或Airflow
2. **增加并行处理能力**：某些Agent可以并行执行，而不是串行
3. **支持子任务分解**：大任务可以分解为多个独立的子任务，分别管理状态
