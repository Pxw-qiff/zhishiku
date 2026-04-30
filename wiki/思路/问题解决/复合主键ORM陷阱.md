---
name: 复合主键ORM陷阱
description: ORM框架下使用复合主键导致updateById/deleteById不可用，到处都是手工查询的教训
type: reference
---

# 复合主键 + ORM 的陷阱

## 教训

用复合主键（如 `(project_id, storyboard_id)` 作为联合 PK）时，ORM 框架的 `updateById()`、`deleteById()` 等单主键方法**全部不可用**。

## 症状

- 代码中到处写 `LambdaUpdateWrapper` 手动构造条件来绕过
- `BaseMapper.updateById(entity)` 编译通过但运行异常
- 新接手的开发者不理解为什么简单的更新要写 wrapper

## 根因

MyBatis-Plus（以及大多数 ORM）的自动 CRUD 是基于单主键设计的：
- `updateById(T entity)` → 读取 `@TableId` 注解的字段值构造 WHERE
- 复合主键无单一 `@TableId` → 框架不知道用什么条件

## 正确做法

```sql
-- 物理主键：纯自增，服务于存储和 ORM
id BIGINT AUTO_INCREMENT PRIMARY KEY

-- 业务约束：普通字段 + 唯一索引
storyboard_no INTEGER NOT NULL
CREATE UNIQUE INDEX uk_project_no ON table (project_id, storyboard_no)
```

### 规则

**让数据库 PK 纯粹服务于存储和 ORM，不要让业务语义侵入物理主键。**

- 业务序号：普通字段，可重排，用唯一索引保证不重复
- 物理主键：自增 ID，永远不变，只用于 ORM 和内部引用

## 适用信号

- 设计表时考虑用 `(a_id, b_id)` 做联合主键
- 发现 `updateById` 不能用
- 表同时存父级信息和子级详情（职责混乱往往和复合主键同时出现）

## 常见错误

- "用联合主键更自然" → 自然的代价是 ORM 不工作
- "可以用 wrapper 绕过" → 每个更新都写 wrapper，代码量翻倍
