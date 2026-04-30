---
name: JSON关联转关联表
description: 用JSON数组存关联ID看似方便实则后患无穷，应在何时拆为独立关联表
type: reference
---

# JSON 关联转关联表

## 通用教训

用 JSON 数组存关联 ID（如 `character_ids = "[1,2,3]"`）看起来方便，一个字段搞定。实际上后患无穷。

## 何时必须拆为关联表

| 需求 | JSON 数组 | 关联表 |
|------|----------|--------|
| 正向查询（分镜用了哪些角色） | ✅ | ✅ |
| 反向查询（角色出现在哪些分镜） | ❌ 全表扫描 | ✅ 索引直查 |
| 级联删除（删除角色→清理关联） | ❌ 逐条读 JSON、修改、写回 | ✅ DELETE WHERE |
| 关联附加属性（出场顺序、权重） | ❌ 需要改 JSON 结构 | ✅ 加列 |
| 数据一致性 | ❌ 无法用外键 | ✅ 外键约束 |

## 决策规则

**只要关联关系需要被以下任一操作涉及，就应该用独立关联表：**
1. 反向查询
2. 级联操作
3. 需要给关联本身加属性

## 常见错误

- "目前只需要正向查，JSON 够了" → 三个月后需要反向查，全表 scan
- "数据量不大，手动处理就行" → 数据量增长后维护成本非线性上升

## 关联表标准模板

```sql
CREATE TABLE ref (
    id             BIGINT AUTO_INCREMENT PRIMARY KEY,
    parent_id      BIGINT NOT NULL,
    child_id       BIGINT NOT NULL,
    sort_order     INT DEFAULT 0,       -- 排序/权重
    created_at     TIMESTAMP DEFAULT NOW()
);
CREATE INDEX idx_ref_parent ON ref (parent_id);
CREATE INDEX idx_ref_child ON ref (child_id);
```
