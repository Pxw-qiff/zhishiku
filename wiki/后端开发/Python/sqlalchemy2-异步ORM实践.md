# SQLAlchemy 2.0 异步ORM实践

**摘要**：> 来源项目：PPT-AI-Bot — 使用 SQLAlchemy 2.0 异步模式 + PostgreSQL + asyncpg 驱动
**标签**：#SQLAlchemy #异步ORM #PostgreSQL #连接池
**创建日期**：2026-04-09

---

# SQLAlchemy 2.0 异步ORM实践

> 来源项目：PPT-AI-Bot — 使用 SQLAlchemy 2.0 异步模式 + PostgreSQL + asyncpg 驱动

---

## 一、异步引擎与会话配置

### 1.1 引擎创建

```python
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

engine = create_async_engine(
    "postgresql+asyncpg://user:pass@host:5432/dbname",
    echo=False,           # 生产环境关闭SQL日志
    pool_size=20,          # 连接池常驻连接数
    max_overflow=10,       # 最大溢出连接数（峰值时临时创建）
    pool_pre_ping=True,    # 每次取连接前ping一次，剔除死连接
    pool_recycle=300,      # 连接回收周期（秒），防止数据库端超时断开
    connect_args={
        "timeout": 30,           # 连接超时（远程数据库首次连接可能较慢）
        "command_timeout": 15,   # 单条SQL执行超时
    },
)
```

**参数选择经验：**
- `pool_size=20` + `max_overflow=10`：总共最多30并发连接，适合中等并发量
- `pool_pre_ping=True`：必开，防止连接闲置过久被数据库踢掉导致报错
- `pool_recycle=300`：5分钟回收，配合数据库的 `idle_in_transaction_session_timeout`

### 1.2 会话工厂

```python
async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,  # 关键：commit后不过期对象属性，避免惰性加载报错
)
```

`expire_on_commit=False` 是异步场景下的 **必要配置**，否则 commit 后访问对象属性会触发同步惰性加载，在异步上下文中直接报错。

### 1.3 FastAPI依赖注入

```python
async def get_db():
    async with async_session_factory() as session:
        try:
            yield session
        finally:
            await session.close()
```

---

## 二、声明式模型

```python
from sqlalchemy.orm import DeclarativeBase

class Base(DeclarativeBase):
    pass
```

SQLAlchemy 2.0 推荐 `DeclarativeBase` 替代旧的 `declarative_base()` 函数。

### 模型示例

```python
from sqlalchemy import Column, String, DateTime, Boolean, JSON
from sqlalchemy.sql import func
import uuid

class Project(Base):
    __tablename__ = "projects"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(String(200), nullable=False)
    status = Column(String(50), default="INIT")
    requirement = Column(JSON, default=dict)     # JSON字段存储结构化需求
    pages_data = Column(JSON, default=list)      # JSON字段存储页面数据
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
```

---

## 三、JSON字段的坑：flag_modified

SQLAlchemy 对 JSON 字段的变更检测依赖对象引用变化。**原地修改 JSON 内容不会被检测到：**

```python
from sqlalchemy.orm.attributes import flag_modified

# 错误写法：修改不会被持久化
project.requirement["topic"] = "新主题"
await db.commit()  # 不会生成UPDATE语句！

# 正确写法：手动标记字段已修改
project.requirement["topic"] = "新主题"
flag_modified(project, "requirement")
await db.commit()  # 正常生成UPDATE
```

---

## 四、自动迁移 vs Alembic

项目中实现了两种方案：

| 方案 | 适用场景 | 实现方式 |
|------|----------|----------|
| **auto_migrate** | 开发环境快速迭代 | 启动时自动对比模型与数据库差异，自动加列/改类型 |
| **Alembic** | 生产环境版本管理 | `alembic revision --autogenerate` 生成迁移脚本 |

---

## 五、实践经验

1. **UUID主键**：使用 `str(uuid.uuid4())` 作为默认值，避免分布式环境ID冲突
2. **JSON字段**：适合存储结构不固定的数据（需求、大纲、页面数据），修改后必须 `flag_modified()`
3. **expire_on_commit=False**：异步ORM必须设置，否则commit后无法访问对象属性
4. **连接池调优**：`pool_pre_ping` + `pool_recycle` 组合解决长期运行服务的连接断开问题
5. **时间字段**：使用 `server_default=func.now()` 让数据库生成时间，避免应用服务器时区不一致

## 相关页面

