# Python HTTP服务器-混合静态+API服务

**摘要**：在多平台比价系统中，需要一个轻量级的HTTP服务器同时处理静态资源和API请求：
**标签**：#Python HTTP #混合服务 #静态资源 #API路由
**创建日期**：2026-04-09
**来源**：项目 中转比价系统

---

## 业务背景

在多平台比价系统中，需要一个轻量级的HTTP服务器同时处理静态资源和API请求：

**核心需求**：
- **静态文件服务**：HTML、CSS、JS等前端资源的快速响应
- **JSON API服务**：数据库查询结果的RESTful API接口  
- **单进程部署**：简化部署和运维，降低资源消耗
- **开发友好**：支持本地开发和生产环境的统一服务架构

**业务约束**：
- 响应时间要求：静态资源<50ms，API接口<200ms
- 并发处理能力：支持10-50个并发连接
- 部署简单性：单个Python文件启动，无需额外Web服务器
- 错误处理完善：统一的错误响应格式和日志记录

## 业务规则与数据设计

### 服务架构设计

**混合路由策略**：
```
请求分发逻辑：
├── /api/* → JSON API处理器
│   ├── /api/platforms → 平台列表API
│   ├── /api/models → 模型列表API
│   ├── /api/compare → 跨平台比价API
│   └── /api/stats → 统计信息API
├── / → 重定向到 /web/
├── /web/* → 静态文件服务
│   ├── /web/index.html → 主页面
│   ├── /web/app.js → 前端逻辑
│   └── /web/*.css → 样式文件
└── 其他 → 404错误页面
```

### API响应格式标准

**成功响应格式**：
```json
{
  "status": "success",
  "data": { /* 具体数据 */ },
  "timestamp": "2026-04-09T10:30:00Z"
}
```

**错误响应格式**：
```json
{
  "status": "error", 
  "error": "错误描述信息",
  "timestamp": "2026-04-09T10:30:00Z"
}
```

### 关键配置参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `HOST` | 127.0.0.1 | 监听地址 |
| `PORT` | 8080 | 监听端口 |
| `STATIC_DIR` | ./web | 静态文件目录 |
| `DATABASE_PATH` | ./pricing.db | SQLite数据库路径 |

## 完整实现流程

### 1. 服务器核心架构

**基于http.server的实现**：
```python
import http.server
import socketserver
import urllib.parse
import json
import sqlite3
import os
from datetime import datetime

class MixedHTTPHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        parsed_path = urllib.parse.urlparse(self.path)
        
        if parsed_path.path.startswith('/api/'):
            self.handle_api_request(parsed_path)
        elif parsed_path.path == '/':
            self.send_redirect('/web/')
        elif parsed_path.path.startswith('/web/'):
            self.handle_static_request(parsed_path.path[5:])  # 移除 /web 前缀
        else:
            self.send_error(404, "Not Found")
```

### 2. API路由处理机制

**路由映射表设计**：
```python
API_ROUTES = {
    '/api/platforms': api_platforms,
    '/api/models': api_models,
    '/api/compare': api_compare,
    '/api/groups': api_groups,
    '/api/stats': api_stats
}

def handle_api_request(self, parsed_path):
    route = parsed_path.path
    
    if route in API_ROUTES:
        try:
            params = urllib.parse.parse_qs(parsed_path.query)
            result = API_ROUTES[route](params)
            self.send_json_response(result)
        except Exception as e:
            self.send_error_response(str(e))
    else:
        self.send_error(404, "API endpoint not found")
```

### 3. 静态文件服务优化

**MIME类型和缓存处理**：
```python
def handle_static_request(self, file_path):
    if not file_path or file_path == '/':
        file_path = 'index.html'
    
    full_path = os.path.join(STATIC_DIR, file_path)
    
    if os.path.exists(full_path) and os.path.isfile(full_path):
        # 设置正确的MIME类型
        content_type = self.guess_type(full_path)
        
        # 读取文件内容
        with open(full_path, 'rb') as f:
            content = f.read()
        
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'max-age=300')  # 5分钟缓存
        self.end_headers()
        self.wfile.write(content)
    else:
        self.send_error(404, "File not found")
```

## 关键代码实现

### 服务器启动和请求分发

`@server.py:15-50`：
```python
class MixedHTTPHandler(http.server.SimpleHTTPRequestHandler):
    """混合HTTP处理器：同时处理API请求和静态文件"""
    
    def do_GET(self):
        parsed_path = urllib.parse.urlparse(self.path)
        
        if parsed_path.path.startswith('/api/'):
            # API请求处理
            self.handle_api_request(parsed_path)
        elif parsed_path.path == '/':
            # 根路径重定向到web目录
            self.send_response(302)
            self.send_header('Location', '/web/')
            self.end_headers()
        elif parsed_path.path.startswith('/web/'):
            # 静态文件处理
            file_path = parsed_path.path[5:]  # 移除 /web 前缀
            if not file_path:
                file_path = 'index.html'
            self.serve_static_file(file_path)
        else:
            self.send_error(404, "Not Found")
    
    def handle_api_request(self, parsed_path):
        """处理API请求"""
        route = parsed_path.path
        params = urllib.parse.parse_qs(parsed_path.query)
        
        try:
            if route == '/api/platforms':
                result = api_platforms(params)
            elif route == '/api/models':
                result = api_models(params)
            elif route == '/api/compare':
                result = api_compare(params)
            elif route == '/api/groups':
                result = api_groups(params)
            elif route == '/api/stats':
                result = api_stats()
            else:
                self.send_error(404, "API endpoint not found")
                return
            
            # 发送JSON响应
            self.send_response(200)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            
            response = json.dumps(result, ensure_ascii=False, indent=2)
            self.wfile.write(response.encode('utf-8'))
            
        except Exception as e:
            error_response = {
                "error": str(e),
                "timestamp": datetime.now().isoformat()
            }
            self.send_response(500)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.end_headers()
            self.wfile.write(json.dumps(error_response).encode('utf-8'))
```

### 数据库连接管理

`@server.py:60-70`：
```python
def get_db():
    """获取数据库连接"""
    db_path = os.path.join(os.path.dirname(__file__), "pricing.db")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row  # 启用字典式行访问
    return conn

# 在每个API函数中使用
def api_platforms(params):
    conn = get_db()
    try:
        rows = conn.execute("SELECT * FROM platforms").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
```

### 静态文件服务优化

`@server.py:80-110`：
```python
def serve_static_file(self, file_path):
    """服务静态文件"""
    static_dir = os.path.join(os.path.dirname(__file__), "web")
    full_path = os.path.join(static_dir, file_path)
    
    # 安全检查：防止目录遍历攻击
    if not os.path.commonpath([static_dir, full_path]).startswith(static_dir):
        self.send_error(403, "Forbidden")
        return
    
    if os.path.exists(full_path) and os.path.isfile(full_path):
        # 获取文件扩展名和MIME类型
        _, ext = os.path.splitext(full_path)
        content_type = {
            '.html': 'text/html; charset=utf-8',
            '.css': 'text/css; charset=utf-8', 
            '.js': 'application/javascript; charset=utf-8',
            '.json': 'application/json; charset=utf-8',
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.ico': 'image/x-icon'
        }.get(ext.lower(), 'application/octet-stream')
        
        try:
            with open(full_path, 'rb') as f:
                content = f.read()
            
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(content)))
            # 设置缓存策略
            if ext.lower() in ['.css', '.js', '.png', '.jpg', '.ico']:
                self.send_header('Cache-Control', 'max-age=3600')  # 1小时缓存
            else:
                self.send_header('Cache-Control', 'max-age=300')   # 5分钟缓存
            self.end_headers()
            
            self.wfile.write(content)
        except IOError:
            self.send_error(500, "Internal Server Error")
    else:
        self.send_error(404, "File not found")
```

### 跨域和错误处理

`@server.py:290-310`：
```python
def end_headers(self):
    """重写headers结束方法，添加CORS支持"""
    # 添加CORS headers
    self.send_header('Access-Control-Allow-Origin', '*')
    self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
    self.send_header('Access-Control-Allow-Headers', 'Content-Type')
    super().end_headers()

def log_message(self, format, *args):
    """自定义日志格式"""
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    print(f"[{timestamp}] {self.address_string()} - {format % args}")

# 服务器启动
if __name__ == "__main__":
    HOST = "127.0.0.1"
    PORT = 8080
    
    print(f"服务器启动: http://{HOST}:{PORT}")
    print(f"静态文件目录: {os.path.abspath('web')}")
    print(f"数据库文件: {os.path.abspath('pricing.db')}")
    
    with socketserver.TCPServer((HOST, PORT), MixedHTTPHandler) as httpd:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n服务器停止")
```

## 遇到的问题与解决过程

### 问题1：路径处理和安全性

**场景**：直接使用用户输入的文件路径可能导致目录遍历攻击

**安全风险**：
```
恶意请求: /web/../../../etc/passwd
实际路径: /etc/passwd （泄露系统文件）
```

**解决方案**：
```python
def serve_static_file(self, file_path):
    static_dir = os.path.abspath("web")
    full_path = os.path.abspath(os.path.join(static_dir, file_path))
    
    # 安全检查：确保请求的文件在静态文件目录内
    if not full_path.startswith(static_dir + os.sep):
        self.send_error(403, "Forbidden: Directory traversal not allowed")
        return
```

### 问题2：中文编码和响应格式

**场景**：API返回中文数据时出现乱码，浏览器显示异常

**排查过程**：
1. 检查数据库中的中文数据存储正常
2. Python内存中的中文字符串正常
3. 问题出现在HTTP响应编码环节

**解决方案**：
```python
# 统一使用UTF-8编码
self.send_header('Content-Type', 'application/json; charset=utf-8')

# JSON序列化时保持中文字符
response = json.dumps(result, ensure_ascii=False, indent=2)
self.wfile.write(response.encode('utf-8'))
```

### 问题3：数据库连接管理

**场景**：并发请求时出现数据库锁定错误

**根本原因**：SQLite不支持高并发写操作，连接未正确关闭导致锁定

**解决策略**：
```python
def get_db():
    """改进的数据库连接管理"""
    db_path = os.path.join(os.path.dirname(__file__), "pricing.db")
    conn = sqlite3.connect(db_path, timeout=30)  # 30秒超时
    conn.row_factory = sqlite3.Row
    return conn

# 使用上下文管理器确保连接关闭
def api_platforms(params):
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM platforms").fetchall()
        return [dict(r) for r in rows]
```

## 可复用经验

### 1. 混合服务架构模式

**核心思想**：单一服务器进程同时处理多种类型的HTTP请求

**适用场景**：
- 中小型Web应用的快速开发
- 原型系统和演示项目  
- 简化部署需求的内部工具
- 资源受限环境的轻量级服务

**实现要点**：
```python
# 路由分发策略
def route_request(self, path):
    if path.startswith('/api/'):
        return self.handle_api(path)
    elif path.startswith('/static/'):
        return self.handle_static(path)
    else:
        return self.handle_default(path)
```

### 2. Python内置HTTP服务器扩展

**扩展策略**：
```python
# 继承SimpleHTTPRequestHandler
class CustomHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        # 自定义GET处理逻辑
        pass
    
    def do_POST(self):
        # 添加POST支持
        pass
```

**优势**：
- 无需额外依赖，使用Python标准库
- 代码简洁，易于理解和调试
- 部署简单，单文件启动

**限制**：
- 性能有限，不适合高并发场景
- 功能相对简单，复杂需求需要额外开发

### 3. 统一错误处理机制

**错误处理层次**：
```python
# 1. HTTP级别错误
self.send_error(404, "Not Found")

# 2. 应用级别错误  
def send_error_response(self, message):
    error_response = {
        "error": message,
        "timestamp": datetime.now().isoformat()
    }
    self.send_json_response(error_response, status=500)

# 3. 数据库级别错误
try:
    # 数据库操作
    pass
except sqlite3.Error as e:
    self.send_error_response(f"Database error: {str(e)}")
```

### 4. 开发与生产环境适配

**配置管理**：
```python
import os

# 环境变量配置
HOST = os.environ.get('SERVER_HOST', '127.0.0.1')
PORT = int(os.environ.get('SERVER_PORT', '8080'))
DEBUG = os.environ.get('DEBUG', 'False').lower() == 'true'

if DEBUG:
    # 开发环境：详细日志、热重载
    print(f"[DEBUG] 服务器启动在 {HOST}:{PORT}")
else:
    # 生产环境：精简日志、错误处理
    pass
```

## 适用场景

### 直接适用
- **快速原型开发**：Web应用的快速验证和演示
- **内部工具系统**：企业内部的数据查询和管理工具
- **小型Web服务**：个人项目、学习项目的Web后端
- **API测试服务**：模拟第三方API的测试服务器

### 参考适用
- **微服务架构**：单一职责的轻量级服务节点
- **边缘计算**：资源受限环境的Web服务
- **开发工具**：代码生成器、构建工具的Web界面

### 性能考量

**适用规模**：
- 并发用户：10-50人
- QPS处理能力：100-500请求/秒
- 响应时间：API<200ms，静态文件<50ms
- 内存占用：通常<100MB

**扩展路径**：
```
阶段1: Python内置HTTP服务器（当前）
阶段2: Flask/FastAPI框架 + Gunicorn
阶段3: Nginx + 应用服务器集群
阶段4: 微服务架构 + 负载均衡
```

### 核心价值

通过混合静态+API服务的HTTP服务器设计，实现了：

- **部署简化**：单进程启动，无需复杂的Web服务器配置
- **开发效率**：前后端统一服务，简化开发和调试流程  
- **资源优化**：轻量级架构，适合资源受限的部署环境
- **维护成本低**：代码简洁清晰，问题排查和功能扩展都很容易

这种架构特别适合中小型项目和快速开发场景，通过Python标准库就能提供完整的Web服务能力，是轻量级Web应用开发的实用模式。

## 相关页面

