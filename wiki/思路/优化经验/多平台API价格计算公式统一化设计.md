---
title: 多平台API价格计算公式统一化设计
category: 项目经验
direction: 系统优化案例
project: Transit-Price-Compare
tags:
  - 价格计算
  - 多平台统一
  - 业务建模
  - 公式设计
scenes:
  - 多平台价格统一计算
  - 异构定价体系适配
  - 跨平台比价系统
pitfalls:
  - UiUiAPI价格系数推导复杂
  - Token计费与Call计费无法直接比价
  - 浮点数精度丢失
created: 2026-04-09
complexity: ⭐⭐⭐
capabilities:
  - 多平台价格统一计算
  - 异构定价体系适配
---
## 业务背景

在多平台API比价系统中，面临不同平台的定价体系完全不同的挑战：

**核心矛盾**：
- **定价单位差异**：云雾API用"⚡"积分，UiUiAPI用"¥"人民币，V-API用"$"美元
- **计费方式差异**：按量计费（Token）vs 按次计费（Call）vs 按秒计费（Second）
- **分组倍率差异**：不同平台的会员等级体系完全不同
- **基础系数差异**：同样的model_ratio=1，在不同平台代表的实际价格不同

**业务约束**：
- 必须支持跨平台同模型价格比较
- 新增平台时不能修改核心计算逻辑
- 价格计算结果必须与各平台网页显示一致
- 支持不同计费类型之间的有效比价展示

## 业务规则与数据设计

### 核心价格计算公式

#### 按量计费（quota_type = 0）
```
输入价格 = model_ratio × base_factor × group_ratio （单位/1M tokens）
输出价格 = model_ratio × completion_ratio × base_factor × group_ratio （单位/1M tokens）
```

#### 按次计费（quota_type = 1）
```
单次价格 = model_price × call_factor × group_ratio （单位/次）
```

#### 按秒计费（quota_type = 2,3,4）
```
每秒价格 = model_price × call_factor × group_ratio （单位/秒）
```

### 平台系数标准化

| 平台 | base_factor | call_factor | currency | 说明 |
|------|-------------|-------------|----------|------|
| 云雾API | 2.0 | 1.0 | ⚡ | New API标准积分系统 |
| 灵芽API | 2.0 | 1.0 | ⚡ | New API标准积分系统 |
| PoloAPI | 2.0 | 1.0 | ⚡ | New API标准积分系统 |
| UiUiAPI | 6.78 | 3.39 | ¥ | CNY充值模式：6.78≈2×7.3×0.4644 |
| V-API | 2.0 | 1.0 | $ | USD美元定价 |

### 关键数据结构

**模型数据**（api_raw_data.json）：
```json
{
  "model_name": "gpt-4",
  "quota_type": 0,
  "model_ratio": 15,
  "completion_ratio": 2,
  "model_price": 0,
  "enable_groups": ["default", "vip", "svip"]
}
```

**分组倍率**：
```json
{
  "group_ratio": {
    "default": 1.0,
    "vip": 0.8,
    "svip": 0.6
  }
}
```

## 完整实现流程

### 1. 数据导入阶段（save_to_db.py）

```
1. 读取platforms.json获取各平台系数
2. 遍历每个平台的api_raw_data.json
3. 对每个模型的每个分组计算实际价格：
   ├─ 按量：ip = mr × bf × gr, op = mr × cr × bf × gr  
   └─ 按次：cp = mp × cf × gr
4. 存储到model_groups表
```

### 2. API查询阶段（server.py）

```
1. /api/compare?model=xxx&platforms=1,2
2. 从数据库查询模型在各平台各分组的预计算价格
3. 按平台分组返回完整价格信息
4. 前端根据quota_type展示不同单位
```

### 3. 前端比价展示（app.js）

```
1. 同类计费方式内比最低价（Token vs Call分开比）
2. 标注"🏆同类最低"
3. 不同计费类型并列显示，不强制比较
```

## 关键代码实现

### 核心价格计算逻辑

`@save_to_db.py:183-189`：
```python
if qt == 0 and mr > 0:
    # 按量计费：输入价 = model_ratio × base_factor × group_ratio
    ip = round(mr * bf * gratio, 6)
    op = round(mr * cr * bf * gratio, 6)
else:
    # 按次/按秒/其他：价格 = model_price × call_factor × group_ratio
    cp = round(mp * cf * gratio, 6)
```

### 平台系数配置

`@platforms.json:7-8,37-38`：
```json
{
  "base_factor": 2.0,    // 按量计费系数
  "call_factor": 1.0,    // 按次计费系数
  "currency": "⚡",       // 价格单位符号
  
  // UiUiAPI特殊系数（CNY充值模式）
  "base_factor": 6.78,   // = 2 × 7.3汇率 × 0.4644充值系数
  "call_factor": 3.39    // = 7.3汇率 × 0.4644充值系数
}
```

### 前端比价逻辑

`@web/app.js:412-416`：
```javascript
// 只在同类计费间比最低价（不同单位不比）
const qtGroups = {};
prices.forEach(p => { (qtGroups[p.qt] = qtGroups[p.qt] || []).push(p); });
const minByQt = {};
Object.entries(qtGroups).forEach(([qt, arr]) => { 
  minByQt[qt] = Math.min(...arr.map(x => x.price)); 
});
```

## 遇到的问题与解决过程

### 问题1：UiUiAPI价格系数推导

**场景**：UiUiAPI显示CNY价格，但API返回的model_ratio与网页价格不匹配

**排查过程**：
1. 网页截图显示gpt-4输入价格为101.70¥/1M tokens
2. API返回model_ratio=15，按公式15×2×1=30，与实际不符
3. 发现平台有"充值价格显示"开关，开启后价格变化
4. 分析充值比例：充值100元获得215.51积分，比例≈0.4644

**根本原因**：UiUiAPI使用CNY充值价格模式，需要额外的汇率和充值比例系数

**解决方案**：
```python
base_factor = 2.0 * 7.3(汇率) * 0.4644(充值系数) = 6.78
call_factor = 7.3(汇率) * 0.4644(充值系数) = 3.39
```

### 问题2：不同计费类型的比价逻辑

**场景**：Token计费和Call计费无法直接比较价格高低

**分析**：
- Token计费：¥/1M tokens
- Call计费：¥/次
- 两者单位不同，无法直接比较

**解决方案**：
1. 在同类计费内比最低价并标注
2. 不同类型并列展示，让用户自行判断
3. 前端用不同颜色和标签区分计费类型

### 问题3：精度丢失和四舍五入

**场景**：价格计算后出现浮点数精度问题

**解决方案**：
```python
ip = round(mr * bf * gratio, 6)  # 保留6位小数
op = round(mr * cr * bf * gratio, 6)
```

## 可复用经验

### 1. 多平台统一计算模式

**核心思想**：通过标准化系数将不同平台的原始数据映射到统一计算空间

**适用模式**：
```
原始值 × 平台系数 × 业务倍率 = 最终值
```

### 2. 配置化系数管理

**优势**：
- 新平台接入只需调整配置文件
- 系数变更不需修改代码
- 支持A/B测试不同系数效果

### 3. 网页快照验证驱动开发

**流程**：
1. 截取平台网页价格快照
2. 用公式计算相同模型价格
3. 对比验证，不符则调整系数
4. 重复验证直到完全匹配

### 4. 计费类型分层比价策略

**策略**：
- 同类比较：找出最优选项
- 异类并列：提供全面信息
- 用户决策：最终选择权给用户

## 适用场景

### 直接适用
- **多平台价格比较系统**：电商比价、服务商比价
- **多币种交易系统**：外汇、数字货币交易
- **多计费模式SaaS**：按量、按次、按时长混合计费

### 参考适用
- **多供应商成本核算**：制造业原料成本比较
- **多渠道费率对比**：支付渠道手续费比较
- **多规格产品定价**：同产品不同规格的价格体系设计

### 核心价值
通过标准化系数和统一公式，将复杂的多平台定价体系简化为可比较、可扩展的数学模型，实现了业务灵活性与技术一致性的平衡。
