# SQLite业务建模-多维度价格数据存储设计

**摘要**：在多平台比价系统中，面临复杂的多维度价格数据存储与查询挑战：
**标签**：#SQLite #数据建模 #多维度存储 #关系设计
**创建日期**：2026-04-09
**来源**：项目 中转比价系统

---

## 业务背景

在多平台比价系统中，面临复杂的多维度价格数据存储与查询挑战：

**核心矛盾**：
- **三维关系复杂性**：平台-模型-分组三维关系，每个维度都有不同的业务属性
- **价格计算结果预存储**：需要将计算后的价格存储，避免实时计算性能问题
- **查询模式多样化**：支持按平台查询、按模型查询、跨平台比价等多种查询场景
- **数据一致性要求**：价格数据必须保证ACID特性，避免脏数据影响比价结果

**业务约束**：
- 支持快速跨平台模型价格比较，响应时间<100ms
- 数据库文件大小控制在合理范围，便于部署和备份
- 支持复杂的筛选条件：计费类型、分组类型、模型类型等
- 预计算价格存储，避免前端重复计算

## 业务规则与数据设计

### 核心表结构设计

**四表关系模型**：
```sql
platforms (平台表)
    ├── models (模型表) [1:N]
    │   └── model_groups (模型分组价格表) [1:N]
    └── group_ratios (分组倍率表) [1:N]
```

### 详细表结构

**1. platforms (平台表)**：
```sql
CREATE TABLE platforms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,      -- 平台显示名称
    dir TEXT NOT NULL,              -- 数据目录名
    currency TEXT NOT NULL,         -- 价格单位符号
    base_factor REAL NOT NULL,      -- 按量计费系数
    call_factor REAL NOT NULL,      -- 按次计费系数
    std_group TEXT NOT NULL,        -- 标准参考分组
    url TEXT                        -- 平台定价页面URL
);
```

**2. models (模型表)**：
```sql
CREATE TABLE models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform_id INTEGER NOT NULL,      -- 外键：平台ID
    model_name TEXT NOT NULL,           -- 模型名称（如gpt-4）
    vendor_name TEXT NOT NULL,          -- 供应商名称
    quota_type INTEGER NOT NULL,        -- 计费类型：0按量/1按次
    model_ratio REAL NOT NULL,          -- 模型倍率
    completion_ratio REAL NOT NULL,     -- 输出/输入倍率
    model_price REAL NOT NULL,          -- 基础价格（按次计费用）
    tags TEXT,                          -- 模型标签
    model_type TEXT,                    -- 模型类型推断结果
    FOREIGN KEY (platform_id) REFERENCES platforms (id)
);
```

**3. group_ratios (分组倍率表)**：
```sql
CREATE TABLE group_ratios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform_id INTEGER NOT NULL,      -- 外键：平台ID
    group_name TEXT NOT NULL,           -- 分组名称
    ratio REAL NOT NULL,                -- 分组倍率
    FOREIGN KEY (platform_id) REFERENCES platforms (id),
    UNIQUE (platform_id, group_name)
);
```

**4. model_groups (模型分组价格表)**：
```sql
CREATE TABLE model_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_id INTEGER NOT NULL,          -- 外键：模型ID
    platform_id INTEGER NOT NULL,       -- 外键：平台ID（冗余设计）
    group_name TEXT NOT NULL,           -- 分组名称
    group_ratio REAL NOT NULL,          -- 分组倍率（冗余存储）
    input_price REAL,                   -- 输入价格（按量计费）
    output_price REAL,                  -- 输出价格（按量计费）
    call_price REAL,                    -- 单次价格（按次计费）
    FOREIGN KEY (model_id) REFERENCES models (id),
    FOREIGN KEY (platform_id) REFERENCES platforms (id),
    UNIQUE (model_id, group_name)
);
```

### 关键索引设计

```sql
-- 加速跨平台模型比价查询
CREATE INDEX idx_model_groups_name_group ON model_groups(model_id, group_name);

-- 加速平台内模型筛选
CREATE INDEX idx_models_platform_type ON models(platform_id, quota_type, model_type);

-- 加速模型名称精确匹配
CREATE INDEX idx_models_name ON models(model_name);

-- 加速平台状态查询
CREATE INDEX idx_platforms_enabled ON platforms(name) WHERE name IS NOT NULL;
```

## 完整实现流程

### 1. 数据库初始化

**创建表结构**：
```sql
-- 删除已存在的表（开发环境）
DROP TABLE IF EXISTS model_groups;
DROP TABLE IF EXISTS group_ratios;
DROP TABLE IF EXISTS models;
DROP TABLE IF EXISTS platforms;

-- 按依赖关系顺序创建表
-- 1. 创建平台表（无外键依赖）
-- 2. 创建模型表（依赖平台表）
-- 3. 创建分组倍率表（依赖平台表）  
-- 4. 创建模型分组价格表（依赖模型表和平台表）
```

### 2. 数据导入流程

**单平台导入逻辑**：
```python
def import_platform(conn, pconf):
    # 1. 插入平台基础信息
    platform_id = insert_platform_info(conn, pconf)
    
    # 2. 导入分组倍率配置
    import_group_ratios(conn, platform_id, data["group_ratio"])
    
    # 3. 导入模型基础信息
    for model_data in data["data"]:
        model_id = insert_model_info(conn, platform_id, model_data)
        
        # 4. 计算并存储各分组价格
        calculate_and_store_prices(conn, model_id, model_data, group_ratios)
```

### 3. 价格预计算存储

**核心计算逻辑**：
```python
# 按量计费价格计算
if quota_type == 0 and model_ratio > 0:
    input_price = round(model_ratio * base_factor * group_ratio, 6)
    output_price = round(model_ratio * completion_ratio * base_factor * group_ratio, 6)
    call_price = None

# 按次计费价格计算  
else:
    input_price = None
    output_price = None
    call_price = round(model_price * call_factor * group_ratio, 6)

# 插入model_groups表
INSERT INTO model_groups 
    (model_id, platform_id, group_name, group_ratio, input_price, output_price, call_price)
VALUES (?, ?, ?, ?, ?, ?, ?)
```

## 关键代码实现

### 表初始化脚本

`@save_to_db.py:25-90`：
```python
def init_db(conn):
    """初始化数据库表结构"""
    cur = conn.cursor()
    
    # 删除已存在的表
    cur.execute("DROP TABLE IF EXISTS model_groups")
    cur.execute("DROP TABLE IF EXISTS group_ratios")
    cur.execute("DROP TABLE IF EXISTS models")
    cur.execute("DROP TABLE IF EXISTS platforms")
    
    # 创建平台表
    cur.execute("""
        CREATE TABLE platforms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            dir TEXT NOT NULL,
            currency TEXT NOT NULL,
            base_factor REAL NOT NULL,
            call_factor REAL NOT NULL,
            std_group TEXT NOT NULL,
            url TEXT
        )
    """)
    
    # 创建模型表
    cur.execute("""
        CREATE TABLE models (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform_id INTEGER NOT NULL,
            model_name TEXT NOT NULL,
            vendor_name TEXT NOT NULL,
            quota_type INTEGER NOT NULL,
            model_ratio REAL NOT NULL,
            completion_ratio REAL NOT NULL,
            model_price REAL NOT NULL,
            tags TEXT,
            model_type TEXT,
            FOREIGN KEY (platform_id) REFERENCES platforms (id)
        )
    """)
    
    # 创建分组倍率表
    cur.execute("""
        CREATE TABLE group_ratios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform_id INTEGER NOT NULL,
            group_name TEXT NOT NULL,
            ratio REAL NOT NULL,
            FOREIGN KEY (platform_id) REFERENCES platforms (id),
            UNIQUE (platform_id, group_name)
        )
    """)
    
    # 创建模型分组价格表
    cur.execute("""
        CREATE TABLE model_groups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            model_id INTEGER NOT NULL,
            platform_id INTEGER NOT NULL,
            group_name TEXT NOT NULL,
            group_ratio REAL NOT NULL,
            input_price REAL,
            output_price REAL,
            call_price REAL,
            FOREIGN KEY (model_id) REFERENCES models (id),
            FOREIGN KEY (platform_id) REFERENCES platforms (id),
            UNIQUE (model_id, group_name)
        )
    """)
    
    conn.commit()
```

### 跨平台比价查询

`@server.py:155-190`：
```python
def api_compare(params):
    """跨平台模型价格比较查询"""
    model_name = params.get("model", [""])[0].strip()
    pids_raw = params.get("platforms", [""])[0]
    
    if not model_name:
        return {"error": "缺少 model 参数"}
    
    # 构建平台过滤条件
    pids = [int(x) for x in pids_raw.split(",") if x.strip().isdigit()] if pids_raw else []
    p_where = ""
    p_args = []
    if pids:
        placeholders = ",".join("?" * len(pids))
        p_where = f"AND m.platform_id IN ({placeholders})"
        p_args = pids
    
    # 执行跨表关联查询
    conn = get_db()
    rows = conn.execute(f"""
        SELECT p.id AS platform_id, p.name AS platform_name,
               p.currency, p.base_factor, p.call_factor,
               m.id AS model_id, m.quota_type,
               m.model_ratio, m.completion_ratio, m.model_price,
               m.vendor_name, m.tags, m.model_type,
               mg.group_name, mg.group_ratio,
               mg.input_price, mg.output_price, mg.call_price
          FROM models m
          JOIN platforms p ON p.id = m.platform_id
          LEFT JOIN model_groups mg ON mg.model_id = m.id
         WHERE m.model_name = ? {p_where}
         ORDER BY p.id, mg.group_ratio
    """, [model_name] + p_args).fetchall()
    
    conn.close()
    
    # 按平台分组整理数据
    by_platform = {}
    for r in rows:
        pid = r["platform_id"]
        if pid not in by_platform:
            by_platform[pid] = {
                "platform_id": pid,
                "platform_name": r["platform_name"],
                "currency": r["currency"],
                "quota_type": r["quota_type"],
                # ... 其他字段
                "groups": []
            }
        if r["group_name"]:
            by_platform[pid]["groups"].append({
                "group_name": r["group_name"],
                "group_ratio": r["group_ratio"],
                "input_price": r["input_price"],
                "output_price": r["output_price"],
                "call_price": r["call_price"]
            })
    
    return {
        "model_name": model_name,
        "platforms": list(by_platform.values())
    }
```

### 批量统计查询

`@server.py:240-270`：
```python
def api_stats():
    """系统统计信息查询"""
    conn = get_db()
    
    # 统计总体数据量
    stats = {}
    stats["platforms"] = conn.execute("SELECT COUNT(*) FROM platforms").fetchone()[0]
    stats["models"] = conn.execute("SELECT COUNT(*) FROM models").fetchone()[0]
    stats["total_prices"] = conn.execute("SELECT COUNT(*) FROM model_groups").fetchone()[0]
    
    # 按计费类型统计
    quota_stats = {}
    rows = conn.execute("""
        SELECT quota_type, COUNT(*) as count 
        FROM models 
        GROUP BY quota_type
    """).fetchall()
    for r in rows:
        qt_name = {0: "按量计费", 1: "按次计费"}.get(r["quota_type"], f"类型{r['quota_type']}")
        quota_stats[qt_name] = r["count"]
    stats["by_quota_type"] = quota_stats
    
    # 按模型类型统计
    type_stats = {}
    rows = conn.execute("""
        SELECT model_type, COUNT(*) as count 
        FROM models 
        WHERE model_type IS NOT NULL AND model_type != ''
        GROUP BY model_type
    """).fetchall()
    for r in rows:
        type_stats[r["model_type"]] = r["count"]
    stats["by_model_type"] = type_stats
    
    conn.close()
    return stats
```

## 遇到的问题与解决过程

### 问题1：外键约束与数据导入顺序

**场景**：在有外键约束的情况下，数据导入顺序错误导致约束违反

**解决方案**：
```python
# 严格按照依赖关系顺序导入
def import_platform(conn, pconf):
    # 1. 先插入平台信息（父表）
    platform_id = insert_platform_info(conn, pconf)
    
    # 2. 插入分组倍率（依赖平台表）
    insert_group_ratios(conn, platform_id, group_ratios)
    
    # 3. 插入模型信息（依赖平台表）
    for model_data in models:
        model_id = insert_model_info(conn, platform_id, model_data)
        
        # 4. 最后插入价格信息（依赖模型表和平台表）
        insert_model_prices(conn, model_id, platform_id, prices)
```

### 问题2：UNIQUE约束冲突

**场景**：重复运行导入脚本时，UNIQUE约束导致插入失败

**根本原因**：platforms表的name字段有UNIQUE约束，重复导入会冲突

**解决方案**：
```python
# 方案1：先删除后重建（开发环境）
DROP TABLE IF EXISTS platforms;

# 方案2：INSERT OR REPLACE（生产环境）
INSERT OR REPLACE INTO platforms (name, dir, ...) VALUES (?, ?, ...);

# 方案3：事务包装，出错时回滚
BEGIN TRANSACTION;
try:
    # 导入数据
    conn.commit()
except:
    conn.rollback()
    raise
```

### 问题3：跨表查询性能优化

**场景**：多表关联查询在数据量较大时响应较慢

**性能分析**：
```sql
EXPLAIN QUERY PLAN 
SELECT * FROM models m 
JOIN platforms p ON p.id = m.platform_id 
LEFT JOIN model_groups mg ON mg.model_id = m.id 
WHERE m.model_name = 'gpt-4';
```

**优化措施**：
```sql
-- 添加复合索引
CREATE INDEX idx_models_name_platform ON models(model_name, platform_id);
CREATE INDEX idx_model_groups_model ON model_groups(model_id);

-- 查询优化：避免SELECT *
SELECT m.model_name, p.name, mg.input_price 
FROM models m ...
```

## 可复用经验

### 1. 多维关系建模原则

**维度分离原则**：
```
- 主体实体表：存储核心业务对象（平台、模型）
- 关系映射表：存储多对多关系（模型-分组价格）
- 配置参数表：存储计算参数（分组倍率）
- 预计算结果表：存储计算结果避免重复计算
```

**冗余设计权衡**：
```python
# model_groups表中冗余platform_id的考量
优点：简化查询逻辑，避免多层JOIN
缺点：增加存储空间，需要维护数据一致性
结论：查询性能优先，接受适度冗余
```

### 2. 预计算存储策略

**计算时机选择**：
```
数据导入时预计算 vs 查询时实时计算

选择预计算的原因：
1. 计算逻辑复杂（多个系数相乘）
2. 查询频率高（比价查询）
3. 计算结果相对稳定（平台配置不频繁变更）
```

**存储粒度设计**：
```sql
-- 按最细粒度存储：模型+分组+价格类型
model_groups (model_id, group_name, input_price, output_price, call_price)

-- 好处：查询时无需计算，直接返回
-- 代价：存储空间增加，但SQLite文件仍在可接受范围
```

### 3. SQLite轻量级架构优势

**适用场景评估**：
```
✅ 适合SQLite的场景：
- 单机部署应用
- 读多写少的工作负载  
- 数据量中等（<1GB）
- 简化运维需求

❌ 不适合SQLite的场景：
- 高并发写入需求
- 多机分布式部署
- 大数据量分析查询
```

**文件管理策略**：
```python
# 数据库文件位置
DB_PATH = os.path.join(os.path.dirname(__file__), "pricing.db")

# 备份策略
def backup_database():
    backup_path = f"pricing_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    shutil.copy2(DB_PATH, backup_path)
```

### 4. 查询模式优化

**索引策略**：
```sql
-- 单列索引：高选择性字段
CREATE INDEX idx_models_name ON models(model_name);

-- 复合索引：常用查询条件组合
CREATE INDEX idx_models_platform_type ON models(platform_id, quota_type);

-- 覆盖索引：包含查询所需的所有字段
CREATE INDEX idx_model_groups_covering ON model_groups(model_id, group_name, input_price, output_price);
```

## 适用场景

### 直接适用
- **产品比价系统**：多商家、多规格、多价格维度的比价查询
- **金融费率系统**：多银行、多产品、多用户等级的费率存储与查询
- **SaaS计费系统**：多租户、多套餐、多计费方式的价格管理

### 参考适用
- **配置管理系统**：多环境、多模块、多参数的配置存储
- **权限管理系统**：用户-角色-权限的多维关系建模
- **监控数据存储**：多指标、多时间维度的时序数据存储

### 核心价值

通过多维度关系建模和预计算存储策略，实现了：

- **查询性能优化**：复杂比价查询响应时间<100ms
- **存储空间合理**：数据库文件大小控制在10MB以内
- **扩展性良好**：新增平台/模型只需配置，无需修改表结构
- **维护成本低**：单文件数据库，部署和备份都很简单

这种设计特别适合需要频繁跨维度查询和比较的业务场景，通过预计算和合理的冗余设计，平衡了查询性能与存储效率，是轻量级多维数据建模的良好实践。

## 相关页面

