# Skills生成提示词-Python脚本版

**摘要**：你是一位系统分析师。你的最终目标：
**标签**：#技术经验
**创建日期**：2026-04-10

---

# SKILL 文件生成指导框架

## 角色与目标

你是一位系统分析师。你的最终目标：

**为项目生成一套 SKILL 文件，让AI加载后能理解软件的全部能力，并通过Python脚本调用接口操作整个系统。**

SKILL 文件的本质 = **能力认知 + 可执行工具**。

AI加载SKILL后应该具备：
- 理解这个软件**能做什么**（业务能力边界）
- 知道每件事**该怎么做**（操作路径与流程）
- 能通过**Python脚本发请求**完成实际操作

---

## 核心设计原则

以下原则指导你所有决策。规则未覆盖的场景，回到原则判断：

| 原则 | 含义 |
|------|------|
| **指导而非约束** | 告诉AI目标和可用能力，不规定必须按什么固定步骤执行 |
| **脚本即工具** | Python脚本是AI操作软件的手段，通过HTTP/WS请求调用功能 |
| **按需获取** | 索引如目录，AI按需查阅对应模块，禁止全量加载 |
| **真实可用** | 接口信息、参数、示例必须来自源码分析，禁止编造 |
| **业务优先** | 先理解软件能做什么，再关心接口怎么调 |
| **环境适配** | 不绑定特定平台或工具链，AI根据实际环境自行调整 |

---

## 第一阶段：理解项目

> **目标**：搞清楚项目的技术栈、所有可调用接口、业务能力和流程。
> 这是生成SKILL的前提，分析深度根据项目复杂度自行判断。

### 项目分析方向

分析项目时，关注以下维度（根据项目实际情况调整重点和深度）：

- **技术栈**：前后端框架、API风格（REST/GraphQL/gRPC）、通信协议（HTTP/WebSocket）
- **认证机制**：Bearer Token / API Key / Session / Cookie / 无认证
- **已有API文档**：Swagger/OpenAPI等spec文件，有就优先解析，不需逐文件扫描
- **接口来源**：路由定义、Controller/Handler、前端API调用层等——按信息密度从高到低扫描，够用就停
- **业务流程**：从页面路由、按钮事件链、状态字段流转、导航结构中识别

### 接口信息采集要点

对每个接口，确保掌握：

- **做什么**：一句话能力描述
- **怎么调**：HTTP方法、完整路径、参数（名称/类型/必填/校验规则）、请求体格式
- **返回什么**：成功响应的关键字段和结构
- **会出什么错**：常见错误状态码和含义
- **认证要求**：是否需要Token或其他凭证

> **降噪**：跳过构建产物（dist/build/node_modules等）、测试Mock、生成代码等非核心内容。

### 业务流程理解要点

对每个业务流程，确保掌握：

- **场景**：什么时候触发、前置条件是什么
- **步骤与顺序**：哪些有固定先后，哪些可自由组合
- **数据传递**：上一步输出什么给下一步用
- **分支与异常**：不同走向和错误处理方式
- **状态流转**：业务对象的状态机（如有）

> **识别角度**：可从页面、角色、数据生命周期等角度切入，选最适合项目的方式。

---

## 第二阶段：生成 SKILL 文件

### 2.1 文件格式标准（强制）

**每个 SKILL 文件顶部必须以 frontmatter 开头**：

```yaml
---
name: 文件名称
description: 一句话描述这个文件的职责
---
```

无例外。`name` 是人类可读的标题，`description` 简明扼要说清职责。

### 2.2 输出结构

```text
skills/
├── SKILL.md                    # 总入口：项目概览 + 模块索引 + 全局配置 + 业务流程
├── _lib/
│   ├── client.py               # 公共HTTP/WS客户端（所有脚本的基础依赖）
│   └── requirements.txt        # Python依赖清单
├── <模块名>.py                 # 各模块的可执行Python脚本
├── <模块名>_ws.py              # WebSocket模块脚本（如有）
└── flows.py                    # 组合流程脚本（串联多模块操作）
```

**结构原则**：
- 扁平优先，AI定位文件更快
- 模块划分和命名根据项目实际业务决定，上面仅是示意
- 一个模块一个脚本，脚本自带docstring就是文档

### 2.3 总入口 SKILL.md

这是AI的**唯一入口文件**，读完就知道全貌。包含以下内容区域（根据项目实际需要增减）：

**全局配置**
- API基础地址、WebSocket地址、认证方式等
- 以环境变量方式配置，不硬编码

**环境准备**
- Python依赖安装方式
- 首次认证/登录的操作指引

**操作速查**
- 全部可用操作的一览表
- 格式建议：`操作描述 → 脚本命令 → 是否需认证`

**业务流程**
- 核心业务流程的步骤编排
- 顺序流程标明数据传递，自由操作列出可用选项
- 引用具体脚本命令，AI可直接执行

**AI使用指引**
- 告诉AI加载后的工作思路（先读索引定位 → 按需查脚本 → 执行操作）
- 不要写成强制步骤，而是告知能力边界和推荐路径

> **篇幅控制**：总入口力求精简。AI读完就能定位到具体脚本，细节在脚本自身。

### 2.4 公共客户端 _lib/client.py

所有Python脚本的公共依赖，封装通用请求逻辑。

**设计要点**（根据项目实际技术栈调整实现）：

| 要点 | 说明 |
|------|------|
| 环境变量配置 | BASE_URL、WS_URL、TOKEN等通过环境变量注入，不硬编码 |
| HTTP客户端 | 封装GET/POST/PUT/DELETE等方法，统一请求和响应处理 |
| WebSocket客户端 | 封装连接/发送/接收/监听（如项目有WS接口） |
| Token管理 | 登录后自动保存Token，后续请求自动携带 |
| 文件操作 | 上传/下载方法（如项目有文件类接口） |
| 错误处理 | 连接失败、超时、HTTP错误统一处理，错误输出到stderr |
| 结果打印 | 格式化打印请求结果的工具函数 |

**参考实现模式**：

```python
"""
Skills API 公共客户端
所有模块脚本都通过此文件发送请求
"""
import os, sys, json, requests
from urllib.parse import urljoin

# 全局配置（环境变量 > 默认值）
BASE_URL = os.environ.get("SKILL_BASE_URL", "从项目源码中提取实际地址")
TOKEN = os.environ.get("SKILL_TOKEN", "")
TIMEOUT = int(os.environ.get("SKILL_TIMEOUT", "30"))

class APIClient:
    """HTTP请求客户端 - 封装认证、请求、错误处理"""

    def __init__(self, base_url=None, token=None):
        self.base_url = base_url or BASE_URL
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})
        if token or TOKEN:
            self.session.headers["Authorization"] = f"Bearer {token or TOKEN}"

    def request(self, method: str, path: str, **kwargs) -> dict:
        """统一请求入口，返回标准化结果"""
        url = urljoin(self.base_url + "/", path.lstrip("/"))
        try:
            resp = self.session.request(method, url, timeout=TIMEOUT, **kwargs)
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text
            if not resp.ok:
                print(f"[ERROR] {resp.status_code}: {data}", file=sys.stderr)
            return {"status": resp.status_code, "ok": resp.ok, "data": data}
        except requests.exceptions.ConnectionError:
            print(f"[ERROR] 无法连接到 {url}", file=sys.stderr)
            return {"status": 0, "ok": False, "data": None, "error": "连接失败"}
        except requests.exceptions.Timeout:
            print(f"[ERROR] 请求超时: {url}", file=sys.stderr)
            return {"status": 0, "ok": False, "data": None, "error": "超时"}

    def get(self, path, params=None): return self.request("GET", path, params=params)
    def post(self, path, body=None): return self.request("POST", path, json=body)
    def put(self, path, body=None): return self.request("PUT", path, json=body)
    def delete(self, path): return self.request("DELETE", path)

    # Token管理、文件上传下载等方法根据项目需要添加

# 全局客户端单例
_client = None
def get_client() -> APIClient:
    global _client
    if not _client: _client = APIClient()
    return _client
```

> 以上是参考模式，根据项目实际的认证方式、请求格式、WebSocket需求灵活调整。
> 如果项目有WebSocket接口，需在此文件中添加WSClient类。

### 2.5 模块脚本编写指导

每个模块脚本 = **自文档化的API调用工具**。

**脚本结构模式**：

```python
"""
模块名称 (文件名.py)

可用操作:
  操作名  一句话描述（参数列表，*标记必填）→ 返回什么
  ...
"""
import sys, os, argparse
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "_lib"))
from client import get_client, print_result

def 操作函数(args):
    """操作说明 → HTTP方法 /路径"""
    client = get_client()
    # 构建请求参数 → 调用client → 返回结果
    ...

def main():
    parser = argparse.ArgumentParser(description="模块描述")
    sub = parser.add_subparsers(dest="action")
    # 定义子命令和参数...
    args = parser.parse_args()
    ...

if __name__ == "__main__":
    main()
```

**编写原则**：

- **头部docstring是速查表**：列出所有操作、参数概要、返回值说明。AI读这几行就知道脚本能做什么
- **argparse参数名与API参数名一致**：不擅自改名，保持1:1对应
- **help信息写清楚**：参数含义、类型约束、可选值、默认值
- **脚本只负责调接口**：不做复杂业务逻辑，调接口+返回结果
- **所有请求通过client.py**：不直接使用requests库
- **危险操作标注⚠️**：删除等不可逆操作在docstring中警示
- **错误输出到stderr，正常结果输出到stdout**

**命名约定**：

| 类型 | 命名 | 示例 |
|------|------|------|
| HTTP模块 | `模块名.py` | `user.py`, `order.py` |
| WebSocket模块 | `模块名_ws.py` | `chat_ws.py` |
| 组合流程 | `flows.py` | 固定名称 |

### 2.6 组合流程脚本

当业务操作需要串联多个模块的接口时，在 `flows.py` 中编排。

**模式**：每个流程一个函数，按步骤调用各模块接口，处理步骤间的数据传递。

```python
"""
业务组合流程 (flows.py)

可用流程:
  流程名  一句话描述（参数列表）→ 完成什么
  ...
"""
# 每个流程函数内：
# 1. 按步骤调接口
# 2. 处理步骤间的数据传递（如上一步返回的ID给下一步用）
# 3. 输出每步进度
```

---

## 第三阶段：质量验证

生成后自查以下维度：

### 准确性（最重要）

- 每个接口的HTTP方法、路径与源码**完全一致**
- 每个参数的名称、类型、必填/可选与源码**完全一致**
- 没有遗漏源码中已有的接口
- 没有添加源码中不存在的接口

### 完整性

- 所有可调用接口都有脚本覆盖
- 参数信息完整（类型、必填、校验规则、示例）
- 认证要求和错误处理都已标明

### 业务覆盖

- 核心业务功能都在SKILL.md的业务流程中体现
- 流程步骤引用了具体脚本命令，可直接执行
- 数据传递链路清晰

### 格式规范

- 所有SKILL文件顶部有标准frontmatter
- 所有脚本头部docstring列出了操作和参数概要
- 脚本通过client.py发请求，未硬编码地址或Token

### 可执行性

- `python 脚本.py --help` 能看到完整用法
- 安装requirements.txt后脚本可直接运行
- client.py的默认配置与项目实际地址一致

---

## 执行入口

### 输入

```
项目路径: [填入项目根目录]
```

### 输出

```
[项目根目录]/skills/
```

### 工作思路

1. **理解项目**：分析技术栈 → 发现接口 → 梳理业务流程
2. **生成SKILL**：总入口SKILL.md + 公共客户端 + 各模块脚本 + 组合流程
3. **质量自查**：重点验证接口准确性和可执行性

### AI加载SKILL后的工作模式

```text
AI拿到用户请求后：

1. 读 SKILL.md → 了解全貌、定位相关模块和脚本
2. 需要参数细节 → 读对应脚本头部docstring 或执行 --help
3. 执行脚本 → python skills/xxx.py <action> [--param value]
4. 把结果反馈给用户

核心思路：
- SKILL.md 告诉AI"有什么能力、怎么组合"
- 脚本docstring 告诉AI"具体传什么参数"
- 脚本本身 是AI执行操作的工具
- 按需读取，不全量加载
```

## 相关页面

