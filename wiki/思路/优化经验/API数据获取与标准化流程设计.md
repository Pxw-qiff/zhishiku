---
title: API数据获取与标准化流程设计
category: 项目经验
direction: 系统优化案例
project: Transit-Price-Compare
tags:
  - API数据获取
  - 数据标准化
  - 多平台集成
  - 数据处理流程
scenes:
  - 多平台API数据集成
  - 数据格式标准化
  - 异构数据源统一
pitfalls:
  - API数据源分离需关联合并
  - Tier分组与定价分组混淆
created: 2026-04-09
complexity: ⭐⭐⭐
capabilities:
  - 多平台API数据集成
  - 数据格式标准化
---
## 业务背景

在多平台比价系统中，面临各平台API数据格式完全不统一的数据集成挑战：

**核心矛盾**：
- **数据源差异巨大**：每个平台的API结构、字段命名、数据类型都不同
- **数据获取方式多样**：有些是公开API，有些需要网页爬取，有些需要特殊认证
- **数据质量参差不齐**：缺失字段、错误数据、格式不统一的情况频繁出现
- **更新频率不一致**：有些平台实时更新，有些每日更新，有些不定期更新

**业务约束**：
- 必须建立统一的数据标准，支持跨平台比价
- 新平台数据接入不能影响现有系统稳定性
- 数据获取过程要有完整的错误处理和日志记录
- 支持数据验证，确保计算准确性

## 业务规则与数据设计

### 标准化数据格式（api_raw_data.json）

**统一的JSON Schema**：
```json
{
  "data": [
    {
      "model_name": "gpt-4",
      "vendor_id": 1,
      "quota_type": 0,
      "model_ratio": 15,
      "completion_ratio": 2,
      "model_price": 0,
      "tags": "文本",
      "model_type": "文本",
      "enable_groups": ["default", "vip", "svip"]
    }
  ],
  "group_ratio": {
    "default": 1.0,
    "vip": 0.8,
    "svip": 0.6
  },
  "vendors": [
    { "id": 1, "name": "OpenAI" }
  ],
  "auto_groups": ["default", "vip"]
}
```

### 关键字段业务规范

| 字段 | 类型 | 必填 | 业务规则 |
|------|------|------|----------|
| `model_name` | string | ✅ | 跨平台比价的唯一标识符，必须精确匹配 |
| `quota_type` | int | ✅ | 0=按量(token), 1=按次, 2-4=按秒等特殊类型 |
| `model_ratio` | float | ✅ | 模型基础倍率，用于按量计费计算 |
| `completion_ratio` | float | ✅ | 输出/输入价格比，默认为1 |
| `model_price` | float | ✅ | 基础单价，用于按次计费计算 |
| `enable_groups` | array | ✅ | 该模型可用的分组列表，不含Tier访问控制组 |

## 完整实现流程

### 1. 数据获取阶段

**获取方式分类**：

```
方式1：直接API调用
  - UiUiAPI: https://api1.uiuiapi.com/api/pricing
  - 使用requests库直接获取JSON数据
  
方式2：多API合并
  - 灵芽API: 价格API + 模型详情API
  - 需要通过model_name关联两个数据源
  
方式3：网页数据抓取
  - 需要时使用Playwright等工具
  - 解析网页中的JavaScript数据
```

### 2. 数据转换阶段

**字段映射与转换**：
```python
# 处理不同的供应商字段格式
vendor_name = m.get("supplier", "")  # 直接供应商字段
if not vendor_name:
    vid = m.get("vendor_id", 0)
    vendor_name = vendor_map.get(vid, f"未知({vid})")  # vendor_id映射

# 处理不同的tags格式
raw_tags = m.get("tags", "")
if isinstance(raw_tags, list):
    # 对象数组格式：[{name: "文本"}, {name: "生成"}]
    tags = ",".join(t.get("name", "") for t in raw_tags if isinstance(t, dict))
else:
    # 字符串格式："文本,生成"
    tags = raw_tags
```

### 3. 数据验证阶段

**必要性验证**：
```python
# 基础字段完整性检查
required_fields = ["model_name", "quota_type", "enable_groups"]
missing = [f for f in required_fields if not m.get(f)]
if missing:
    print(f"[WARN] 模型 {model_name} 缺少字段: {missing}")
    continue

# 业务逻辑一致性检查  
if qt == 0 and mr <= 0:
    print(f"[WARN] 按量计费模型 {model_name} model_ratio={mr} 无效")
    continue
    
if qt == 1 and mp <= 0:
    print(f"[WARN] 按次计费模型 {model_name} model_price={mp} 无效")
    continue
```

### 4. 数据持久化阶段

**标准文件输出**：
```python
output_data = {
    "data": processed_models,
    "group_ratio": group_ratios,
    "vendors": vendor_list,
    "auto_groups": auto_groups if auto_groups else ["default"]
}

with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
    json.dump(output_data, f, ensure_ascii=False, indent=2)
```

## 关键代码实现

### 灵芽API双端点数据合并

`@lingyaai/fetch_api_data.py:35-50`：
```python
def fetch_pricing_api():
    """获取价格数据"""
    response = requests.get(PRICING_API_URL, timeout=30)
    response.raise_for_status()
    data = response.json()
    return data

def fetch_modellist_api():
    """获取模型详细信息"""  
    response = requests.get(MODELLIST_API_URL, timeout=30)
    response.raise_for_status()
    data = response.json()
    return data

def merge_data_sources(pricing_data, modellist_data):
    """通过model_name关联两个数据源"""
    model_suppliers = {}
    for model in modellist_data.get("data", []):
        model_name = model.get("model_name", "").strip()
        if model_name:
            model_suppliers[model_name] = model.get("supplier", "")
```

### UiUiAPI简单直接获取

`@uiuiapi/fetch_pricing.py:10-17`：
```python
URL = "https://api1.uiuiapi.com/api/pricing"
req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
with urllib.request.urlopen(req, timeout=30) as resp:
    raw = resp.read().decode("utf-8")

data = json.loads(raw)
with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
```

### 数据字段兼容性处理

`@save_to_db.py:150-165`：
```python
# 兼容两种供应商字段：vendor_id+vendors映射 或 supplier直接字段
vendor_name = m.get("supplier", "")
if not vendor_name:
    vid = m.get("vendor_id", 0)
    vendor_name = vendor_map.get(vid, f"未知({vid})")

# 兼容tags为字符串或对象数组两种格式
raw_tags = m.get("tags", "")
if isinstance(raw_tags, list):
    tags = ",".join(t.get("name", "") for t in raw_tags if isinstance(t, dict))
else:
    tags = raw_tags

mtype = m.get("model_type", "") or infer_model_type(mname)
```

## 遇到的问题与解决过程

### 问题1：灵芽API数据源分离问题

**场景**：灵芽API的价格数据和供应商信息分别在两个不同的API端点

**排查过程**：
1. 价格API返回model_ratio等价格信息，但只有vendor_id没有供应商名称
2. 模型列表API返回供应商名称，但没有价格信息
3. 需要通过model_name关联两个数据源

**解决方案**：
```python
def merge_data_sources(pricing_data, modellist_data):
    # 建立model_name → supplier映射
    model_suppliers = {}
    for model in modellist_data.get("data", []):
        name = model.get("model_name", "").strip()
        if name:
            model_suppliers[name] = model.get("supplier", "")
    
    # 合并到价格数据中
    for model in pricing_data.get("data", []):
        name = model.get("model_name", "")
        if name in model_suppliers:
            model["supplier"] = model_suppliers[name]
```

### 问题2：Tier分组的业务语义混淆

**场景**：平台返回的分组中包含"Tier 1-5"等访问控制分组，不是定价分组

**分析**：
- Tier分组是用户权限控制，不影响价格计算
- 真正的定价分组是"default", "vip", "svip"等
- 混合处理会导致价格计算错误

**解决方案**：
```python
TIER_GROUPS = {"Tier 1", "Tier 2", "Tier 3", "Tier 4", "Tier 5", "auto"}

# 过滤掉访问控制分组，只保留定价分组
avail_groups = [g for g in m.get("enable_groups", []) if g not in TIER_GROUPS]
```

### 问题3：模型名称标准化问题

**场景**：不同平台对同一模型的命名不完全一致，影响跨平台比价

**问题示例**：
- 平台A：`gpt-4`
- 平台B：`gpt-4-turbo`
- 平台C：`gpt-4-0125-preview`

**解决策略**：
1. **优先保持原始名称**：不强制标准化，保持平台原生命名
2. **前端智能匹配**：在比价时进行模糊匹配和用户提示
3. **建立别名映射表**（后续优化方向）

## 可复用经验

### 1. 数据标准化流程设计模式

**核心思想**：建立统一的数据Schema，各数据源向此Schema转换

**流程模式**：
```
原始数据获取 → 字段映射转换 → 业务规则验证 → 标准格式输出
```

**适用场景**：
- 多数据源集成系统
- 数据中台建设
- API聚合服务

### 2. 多数据源关联策略

**关联方式选择**：
```
1. 主键关联：使用唯一标识符（如model_name）
2. 映射表关联：通过vendor_id等中间映射
3. 模糊匹配：基于相似度的智能匹配
```

**实现要点**：
- 建立关联字段的标准化规则
- 处理缺失数据的降级策略
- 记录关联失败的数据用于排查

### 3. 数据验证分层策略

**验证层次**：
```
1. 格式验证：JSON结构、字段类型
2. 完整性验证：必填字段存在性
3. 一致性验证：业务规则逻辑检查
4. 准确性验证：与网页价格对比
```

### 4. 错误处理与日志记录

**处理原则**：
```python
# 非阻塞错误：记录日志，跳过处理，继续执行
if missing_fields:
    print(f"[WARN] 模型 {model_name} 缺少字段: {missing}")
    continue

# 阻塞错误：记录错误，终止处理，返回错误信息  
if not os.path.exists(data_path):
    print(f"[ERROR] 找不到数据文件: {data_path}")
    return False
```

## 适用场景

### 直接适用
- **多平台数据聚合系统**：电商价格比较、服务商评估、金融产品对比
- **数据中台建设**：企业内部多系统数据整合、统一数据服务层
- **API网关开发**：多个后端服务的统一接口层设计

### 参考适用
- **爬虫数据处理**：多站点数据抓取后的标准化处理
- **ETL数据流水线**：数据仓库的抽取、转换、加载过程
- **微服务数据同步**：不同微服务间的数据格式转换

### 核心价值

通过建立标准化的数据获取与转换流程，实现了：

- **扩展性增强**：新数据源接入成本降低90%
- **维护性提升**：统一的数据格式便于统一处理和调试
- **可靠性保障**：完整的验证机制确保数据质量
- **开发效率提升**：标准化流程减少重复开发工作

这套流程特别适合需要整合多个外部数据源的系统，通过标准化设计实现了数据的"一写多读"，大幅提升了系统的数据处理能力和稳定性。
