# Go GORM 多数据库兼容迁移实战

**摘要**：> 来源项目：AI API 网关，同时支持 SQLite / MySQL >= 5.7.8 / PostgreSQL >= 9.6 三种数据库。
**标签**：#GORM #数据库迁移 #多DB兼容 #SQLite
**创建日期**：2026-04-09

---

# Go GORM 多数据库兼容迁移实战

> 来源项目：AI API 网关，同时支持 SQLite / MySQL >= 5.7.8 / PostgreSQL >= 9.6 三种数据库。

## 核心挑战

一套代码同时兼容三种数据库的 DDL 差异、SQL 方言差异和类型差异。

## 经验总结

### 1. 保留字列名的跨库处理

SQL 保留字（如 `group`、`key`）在不同数据库中引用方式不同：

```go
// model/main.go — 启动时根据数据库类型初始化列引用变量
var commonGroupCol string
var commonKeyCol string

func initCol() {
    if common.UsingPostgreSQL {
        commonGroupCol = `"group"`   // PostgreSQL 用双引号
        commonKeyCol   = `"key"`
    } else {
        commonGroupCol = "`group`"   // MySQL/SQLite 用反引号
        commonKeyCol   = "`key`"
    }
}
```

**要点**：将差异在启动时一次性解决，业务代码全部用变量引用，避免到处写 `if-else`。

### 2. 布尔值兼容

```go
var commonTrueVal  string  // PostgreSQL: "true",  MySQL/SQLite: "1"
var commonFalseVal string  // PostgreSQL: "false", MySQL/SQLite: "0"
```

**要点**：PostgreSQL 严格区分布尔与整数，原生 SQL 中必须用 `true`/`false`，GORM 方法不受影响。

### 3. SQLite 的 ALTER TABLE 限制

SQLite 不支持 `ALTER COLUMN`、`DROP COLUMN`（旧版本），新增字段只能用 `ADD COLUMN`。

```go
// 增量迁移策略：定义每个字段的 DDL，逐个检查并添加
type sqliteColumnDef struct {
    Name string
    DDL  string
}

func ensureSubscriptionPlanTableSQLite() error {
    required := []sqliteColumnDef{
        {Name: "plan_group",  DDL: "`plan_group` text DEFAULT ''"},
        {Name: "qps_limit",   DDL: "`qps_limit` integer DEFAULT 0"},
        {Name: "new_field",   DDL: "`new_field` integer DEFAULT 0"},
    }
    // 检查表是否存在 → 不存在则建表
    // 存在则逐个检查字段 → 缺失则 ALTER TABLE ADD COLUMN
}
```

**要点**：
- SQLite 迁移必须手写，不能依赖 GORM AutoMigrate 的列修改能力
- 建表 SQL 和增量迁移定义要同步维护，新增字段两处都要加

### 4. 双迁移路径设计

```
migrateDB()     — 备用迁移（GORM AutoMigrate，简单但慢）
migrateDBFast() — 主迁移（并发迁移器，ENABLE_DB_MIGRATE=true 启用）
```

**要点**：生产环境表多、字段多时，串行 AutoMigrate 非常慢。项目采用并发迁移器加速，失败自动降级到串行迁移。

### 5. JSON 存储统一用 TEXT

```go
// ❌ 错误：使用 PostgreSQL 特有的 JSONB 类型
ModelLimits string `gorm:"type:jsonb"`

// ✅ 正确：统一使用 TEXT，应用层做 JSON 序列化
ModelLimits string `gorm:"type:text"`
```

**要点**：`JSONB` 只有 PostgreSQL 支持，SQLite/MySQL 不兼容。JSON 查询需求通过应用层实现而非数据库操作符。

### 6. MySQL 中文支持检查

```go
// 启动时主动检查 MySQL 连接和表的字符集
func checkMySQLChineseSupport(db *gorm.DB) error {
    // 1) 检查连接字符集（character_set_client, character_set_connection）
    // 2) 检查所有表的排序规则是否支持中文（utf8mb4, utf8, gbk, gb18030, big5）
    // 不支持则 panic 并给出修复建议
}
```

**要点**：比起运行时报错乱码，不如启动时直接检查并报错，附上明确的修复SQL。

## 禁区清单

| 操作 | 原因 | 替代方案 |
|------|------|----------|
| `GROUP_CONCAT` | MySQL 独有 | 应用层拼接或使用子查询 |
| `@>`, `?` JSONB 操作符 | PostgreSQL 独有 | 应用层 JSON 解析后过滤 |
| `ALTER COLUMN` | SQLite 不支持 | `ADD COLUMN` + 数据迁移 |
| `SERIAL` / `AUTO_INCREMENT` | 方言差异 | GORM 自动处理主键 |
| `JSONB` 类型 | 非通用类型 | `TEXT` + 应用层序列化 |

## 实用模式

```go
// 需要写原生 SQL 时，使用数据库标志做分支
if common.UsingPostgreSQL {
    db.Exec(`UPDATE users SET "group" = $1 WHERE id = $2`, group, id)
} else {
    db.Exec("UPDATE users SET `group` = ? WHERE id = ?", group, id)
}

// 优先使用 GORM 方法，自动处理方言差异
db.Model(&User{}).Where("id = ?", id).Update("group", group)
```

## 相关页面

