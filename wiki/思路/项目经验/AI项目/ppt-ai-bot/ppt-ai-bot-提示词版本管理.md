---
title: 提示词在线版本管理系统
category: 项目经验
direction: AI项目
project: PPT-AI-Bot
tags:
  - 提示词管理
  - 版本控制
  - Redis缓存
  - 动态配置
  - 在线更新
scenes:
  - PPT-AI-Bot需要频繁调整Agent提示词，不能每次都重启服务
  - AI产品运营人员需要在后台直接修改AI行为，不依赖开发人员
  - 产品经理说：提示词改坏了要能快速回滚到上一个版本
pitfalls:
  - Redis缓存导致更新后5分钟内不生效（更新时主动delete已解决）
  - 激活操作只切换is_active不会清缓存导致不生效
  - 提示词不存在时Agent直接崩溃而非给友好提示
created: 2026-04-10
complexity: ⭐⭐
capabilities:
  - PPT-AI-Bot需要频繁调整Agent提示词，不能每次都
  - AI产品运营人员需要在后台直接修改AI行为，不依赖开发人员
---

# 提示词在线版本管理系统

> PPT-AI-Bot 中的 `PromptService`：提示词存数据库（带版本号），Redis 缓存加速读取，管理员可通过后台在线创建/更新/回滚提示词，更新后立即清缓存保证生效，全程无需重启服务。

---

## 业务背景

PPT-AI-Bot 有五个 AI Agent（需求分析/大纲生成/内容生成/视觉方案/搜索），每个 Agent 有独立提示词。提示词的质量直接决定生成效果，在产品迭代阶段需要**频繁调整**：

- 运营人员发现某个 Agent 生成的大纲结构不够合理 → 调整提示词
- 测试时发现内容 Agent 生成的内容太短 → 修改提示词要求字数
- 新版本提示词效果不好 → 需要快速回滚到上一个版本

如果提示词硬编码在代码中，每次调整都需要走代码发布流程（修改→测试→部署），耗时长且有风险。

---

## 数据设计

### Prompt 表

```python
class Prompt(Base):
    __tablename__ = "prompts"

    id          = Column(Integer, primary_key=True, autoincrement=True)
    agent_name  = Column(String(100), nullable=False)   # agent唯一标识，如 requirement_agent
    content     = Column(Text, nullable=False)           # 提示词正文
    version     = Column(Integer, nullable=False)        # 版本号（同agent内递增）
    is_active   = Column(Boolean, default=True)          # 是否为当前激活版本
    description = Column(String(500))                    # 版本说明（如"优化大纲结构"）
    updated_by  = Column(String(100))                    # 操作人（admin user_id）
    created_at  = Column(DateTime, default=datetime.utcnow)
    updated_at  = Column(DateTime, onupdate=datetime.utcnow)
```

**设计要点**：
- `agent_name` + `version` 唯一标识一个版本
- 每个 `agent_name` 同一时刻只有一条 `is_active=True` 的记录
- 旧版本不删除，`is_active=False` 保留作版本历史，支持随时回滚

### Agent 名称约定

| agent_name | 对应 Agent |
|-----------|----------|
| `requirement_agent` | 需求分析 |
| `outline_agent` | 大纲生成 |
| `content_agent` | 内容生成 |
| `visual_agent` | 视觉方案 |
| `search_agent` | 资料搜索 |

---

## 完整实现流程

### 读取提示词（Agent 调用时）

```
Agent.run() → PromptService.get_prompt(agent_name)
  ├─ 1. Redis GET "prompt:{agent_name}"
  │      └─ 命中 → 直接返回（不查数据库）
  ├─ 2. 未命中 → 查数据库
  │      SELECT * FROM prompts WHERE agent_name=? AND is_active=True
  ├─ 3. 找到 → Redis SETEX("prompt:{agent_name}", 300, content)
  │           → 返回 content
  └─ 4. 未找到 → raise FileNotFoundError("提示词未找到，请在管理后台添加: {agent_name}")
```

**TTL 300 秒（5分钟）**：平衡读性能和更新延迟。更新时主动清缓存，实际延迟为 0。

### 更新提示词（管理员操作）

```
PUT /admin/prompts/{agent_name}
  body: { content, description }

  PromptService.update_prompt(agent_name, content, updated_by)
  ├─ 1. 查当前激活版本 → current（is_active=True）
  ├─ 2. current.is_active = False（旧版本归档）
  ├─ 3. 创建新 Prompt：version=current.version+1，is_active=True
  ├─ 4. db.commit()
  └─ 5. cache.delete("prompt:{agent_name}")  ← 主动清缓存，更新立即生效
```

### 版本回滚（激活历史版本）

```
PUT /admin/prompts/{prompt_id}/activate

  ├─ 1. 查目标版本记录（by id）
  ├─ 2. UPDATE prompts SET is_active=False WHERE agent_name={agent_name}（全部归档）
  ├─ 3. 目标版本 is_active = True
  ├─ 4. db.commit()
  └─ （注意：此处未清 Redis 缓存 → 是已知问题，见下方）
```

### 创建全新提示词（首次添加）

```
POST /admin/prompts
  body: { agent_name, content, description }

  ├─ 1. 查该 agent_name 的最大 version 号
  ├─ 2. 将该 agent_name 所有旧版本设为 is_active=False
  ├─ 3. 创建新版本：version=max+1，is_active=True
  └─ 4. db.commit()
```

---

## 关键代码实现

### PromptService

```python
class PromptService:
    def __init__(self, db: AsyncSession, cache: aioredis.Redis):
        self.db = db
        self.cache = cache  # Redis连接由调用方传入

    async def get_prompt(self, agent_name: str) -> str:
        """读取提示词：Redis缓存 → 数据库"""
        cache_key = f"prompt:{agent_name}"
        cached = await self.cache.get(cache_key)
        if cached:
            logger.debug(f"提示词命中缓存: {agent_name}")
            return cached if isinstance(cached, str) else cached.decode()

        result = await self.db.execute(
            select(Prompt).where(
                Prompt.agent_name == agent_name,
                Prompt.is_active == True,
            )
        )
        db_prompt = result.scalar_one_or_none()
        if db_prompt:
            await self.cache.setex(cache_key, CACHE_TTL, db_prompt.content)
            logger.info(f"提示词从数据库加载: {agent_name}, version={db_prompt.version}")
            return db_prompt.content

        raise FileNotFoundError(f"提示词未找到，请在管理后台添加: {agent_name}")

    async def update_prompt(self, agent_name: str, content: str, updated_by: str):
        """更新提示词：创建新版本 + 清缓存"""
        result = await self.db.execute(
            select(Prompt).where(
                Prompt.agent_name == agent_name, Prompt.is_active == True
            )
        )
        current = result.scalar_one_or_none()
        if current:
            current.is_active = False  # 归档旧版本

        new_version = (current.version + 1) if current else 1
        self.db.add(Prompt(
            agent_name=agent_name,
            content=content,
            version=new_version,
            is_active=True,
            updated_by=updated_by,
        ))
        await self.db.commit()

        # 主动清缓存，更新立即生效（不等5分钟过期）
        await self.cache.delete(f"prompt:{agent_name}")
        logger.info(f"提示词更新: agent={agent_name}, version={new_version}, by={updated_by}")
```

### Agent 中调用（以 OrchestrationService 为例）

```python
# OrchestrationService 初始化时建立 PromptService
async with async_session_factory() as db:
    cache = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    prompt_service = PromptService(db, cache)

    # 各 Agent 在 run() 中读取提示词
    system_prompt = await prompt_service.get_prompt("outline_agent")
```

---

## 遇到的问题与解决过程

### 问题1：`activate_prompt` 回滚后缓存未清除，提示词不切换

**场景**：管理员激活了历史版本（v1），但 AI 还是用的 v3（缓存中的版本）。

**根因**：`activate_prompt` 接口只更新了数据库的 `is_active`，没有清除 Redis 缓存。与 `update_prompt` 不同，`activate` 操作绕过了 `PromptService.update_prompt`，直接操作数据库。

**解决**（应修复）：在 `activate_prompt` 接口的数据库操作后增加：

```python
# 激活接口也需要清缓存
cache = aioredis.from_url(settings.REDIS_URL)
await cache.delete(f"prompt:{p.agent_name}")
await cache.close()
```

### 问题2：新项目首次部署没有提示词，Agent 直接崩溃

**场景**：刚部署的系统，数据库中没有任何提示词记录，Agent 调用时抛 `FileNotFoundError`，整个 WebSocket 会话崩溃。

**根因**：`get_prompt` 找不到提示词时直接 raise，没有降级方案。

**处理**：现有实现选择**直接报错不降级**（提供明确错误信息提示管理员添加），避免用空提示词或错误提示词偷偷运行。部署规范应包含初始化提示词的步骤。

### 问题3：多 Agent 并发读取同一提示词时缓存穿透

**场景**：系统刚启动，缓存为空，多个 Agent 同时调用 `get_prompt("outline_agent")`，全部穿透到数据库，产生 N 次相同查询。

**现状**：并发量较低时可接受。严格解法需要加分布式锁或 singleflight 模式，当前未实现。

---

## 可复用经验

1. **版本管理不要删旧数据**：`is_active=False` 归档而非物理删除，所有历史版本永久保留，支持随时回滚、审计、对比。这是配置类数据的通用设计。

2. **写操作后主动清缓存**：比依赖 TTL 过期更可靠。`update_prompt` 末尾的 `cache.delete(key)` 确保更新立即生效，TTL 只是兜底保障。

3. **缓存 Key 设计**：`prompt:{agent_name}` 而非 `prompt:{id}`，按业务维度（agent名称）缓存，与使用方的查询维度一致，不需要先查 ID 再查缓存。

4. **提示词找不到要给明确错误**：不要返回空字符串或 None 让 AI 用坏提示词运行，直接报错并告知管理员如何修复（`"请在管理后台添加: {agent_name}"`），运维友好。

5. **PromptService 依赖注入 Redis 而非自建连接**：Redis 连接由调用方传入，方便测试时 mock，也方便复用调用方已有的连接池。

---

## 适用场景

- 任何依赖 AI 提示词的产品，都应该把提示词外化到数据库，而非硬编码在代码中
- 需要运营/产品人员能自助调整 AI 行为的系统
- 需要快速迭代提示词且要求可回滚的 AI 产品
