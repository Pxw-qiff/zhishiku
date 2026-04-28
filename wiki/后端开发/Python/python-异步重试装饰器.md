# Python异步重试装饰器设计与实现

**摘要**：在网络请求、API调用、数据库操作等场景中，经常需要处理临时性失败，通过重试机制提升系统的稳定性和容错能力。
**标签**：#Python装饰器 #异步编程 #重试机制 #错误处理
**创建日期**：2026-04-09

---

# Python异步重试装饰器设计与实现

## 背景与问题

### 业务场景
在网络请求、API调用、数据库操作等场景中，经常需要处理临时性失败，通过重试机制提升系统的稳定性和容错能力。

### 核心需求
1. **同步和异步函数统一支持**：既支持普通函数，也支持async函数
2. **灵活的重试策略**：支持固定间隔、指数退避、自定义延迟策略  
3. **异常类型筛选**：只对特定类型的异常进行重试
4. **日志记录**：详细记录重试过程和失败原因
5. **简洁的使用方式**：通过装饰器简化重试逻辑

### 问题挑战
- **同步异步兼容**：需要区分处理sync和async函数
- **异常传播**：重试失败后需要正确传播最后一次的异常
- **资源管理**：异步重试时要正确处理asyncio.sleep

## 方案设计

### 核心设计思路

采用**装饰器工厂模式**，提供统一的重试接口，内部根据函数类型自动选择同步或异步实现：

```python
# 使用方式
@retry(max_attempts=3, delay=1, exceptions=(ConnectionError, TimeoutError))
async def api_call():
    # 网络请求代码
    pass

@async_retry(max_attempts=5, delay=2, exceptions=(ValueError,))
async def async_operation():
    # 异步操作代码
    pass
```

### 架构组件设计

```
装饰器工厂
    │
    ├── retry(同步函数重试装饰器)
    │   ├── 参数验证
    │   ├── 重试循环
    │   ├── time.sleep延迟
    │   └── 异常处理
    │
    └── async_retry(异步函数重试装饰器)
        ├── 参数验证  
        ├── 异步重试循环
        ├── asyncio.sleep延迟
        └── 异常处理
```

## 关键实现

### 1. 同步函数重试装饰器

```python
import functools
import asyncio
from utils.logger import logger

def retry(max_attempts=3, delay=1, exceptions=(Exception,)):
    """同步函数重试装饰器
    
    Args:
        max_attempts: 最大重试次数
        delay: 重试间隔（秒）
        exceptions: 需要重试的异常类型元组
        
    Returns:
        装饰后的函数
        
    Examples:
        @retry(max_attempts=3, delay=1, exceptions=(ConnectionError,))
        def network_request():
            # 可能失败的网络请求
            pass
    """
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            
            for attempt in range(max_attempts):
                try:
                    # 尝试执行原函数
                    return func(*args, **kwargs)
                    
                except exceptions as e:
                    last_exception = e
                    
                    if attempt < max_attempts - 1:
                        # 还有重试机会，记录警告日志
                        logger.warning(
                            f'{func.__name__} 重试 {attempt+1}/{max_attempts}: {str(e)}', 
                            module='retry'
                        )
                        
                        # 延迟重试（可选择指数退避）
                        import time
                        sleep_time = delay * (attempt + 1)  # 线性增长延迟
                        time.sleep(sleep_time)
                    else:
                        # 重试次数用完，记录错误日志
                        logger.error(
                            f'{func.__name__} 重试失败: {str(e)}', 
                            module='retry'
                        )
            
            # 抛出最后一次的异常
            raise last_exception
            
        return wrapper
    return decorator
```

### 2. 异步函数重试装饰器

```python
def async_retry(max_attempts=3, delay=1, exceptions=(Exception,)):
    """异步函数重试装饰器
    
    Args:
        max_attempts: 最大重试次数
        delay: 重试间隔（秒）
        exceptions: 需要重试的异常类型元组
        
    Returns:
        装饰后的异步函数
        
    Examples:
        @async_retry(max_attempts=5, delay=2, exceptions=(aiohttp.ClientError,))
        async def async_api_call():
            # 异步网络请求
            pass
    """
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            last_exception = None
            
            for attempt in range(max_attempts):
                try:
                    # 尝试执行原异步函数
                    return await func(*args, **kwargs)
                    
                except exceptions as e:
                    last_exception = e
                    
                    if attempt < max_attempts - 1:
                        # 还有重试机会
                        logger.warning(
                            f'{func.__name__} 重试 {attempt+1}/{max_attempts}: {str(e)}', 
                            module='retry'
                        )
                        
                        # 异步延迟
                        sleep_time = delay * (attempt + 1)
                        await asyncio.sleep(sleep_time)
                    else:
                        # 重试失败
                        logger.error(
                            f'{func.__name__} 重试失败: {str(e)}', 
                            module='retry'
                        )
            
            # 抛出最后一次的异常
            raise last_exception
            
        return wrapper
    return decorator
```

### 3. 增强版重试装饰器（支持更多策略）

```python
import random
from enum import Enum
from typing import Union, Callable, Tuple, Type

class RetryStrategy(Enum):
    """重试策略枚举"""
    FIXED = "fixed"           # 固定间隔
    LINEAR = "linear"         # 线性增长
    EXPONENTIAL = "exponential"  # 指数退避
    RANDOM = "random"         # 随机间隔

def advanced_retry(
    max_attempts: int = 3, 
    delay: Union[int, float] = 1,
    strategy: RetryStrategy = RetryStrategy.LINEAR,
    jitter: bool = True,
    max_delay: Union[int, float] = 60,
    exceptions: Tuple[Type[Exception], ...] = (Exception,),
    on_retry: Callable = None
):
    """增强版重试装饰器，支持多种重试策略
    
    Args:
        max_attempts: 最大重试次数
        delay: 基础延迟时间
        strategy: 重试策略
        jitter: 是否添加随机抖动
        max_delay: 最大延迟时间
        exceptions: 需要重试的异常类型
        on_retry: 重试时的回调函数
    """
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            
            for attempt in range(max_attempts):
                try:
                    return func(*args, **kwargs)
                    
                except exceptions as e:
                    last_exception = e
                    
                    if attempt < max_attempts - 1:
                        # 计算延迟时间
                        sleep_time = _calculate_delay(
                            delay, attempt, strategy, jitter, max_delay
                        )
                        
                        # 执行重试回调
                        if on_retry:
                            on_retry(attempt + 1, e, sleep_time)
                        
                        logger.warning(
                            f'{func.__name__} 重试 {attempt+1}/{max_attempts}, '
                            f'延迟 {sleep_time:.2f}s: {str(e)}', 
                            module='retry'
                        )
                        
                        import time
                        time.sleep(sleep_time)
                    else:
                        logger.error(f'{func.__name__} 重试失败: {str(e)}', module='retry')
            
            raise last_exception
            
        return wrapper
    return decorator

def _calculate_delay(base_delay, attempt, strategy, jitter, max_delay):
    """计算延迟时间"""
    if strategy == RetryStrategy.FIXED:
        delay = base_delay
    elif strategy == RetryStrategy.LINEAR:
        delay = base_delay * (attempt + 1)
    elif strategy == RetryStrategy.EXPONENTIAL:
        delay = base_delay * (2 ** attempt)
    elif strategy == RetryStrategy.RANDOM:
        delay = random.uniform(base_delay, base_delay * 3)
    else:
        delay = base_delay
    
    # 添加抖动（避免惊群效应）
    if jitter:
        jitter_value = delay * 0.1 * random.random()
        delay += jitter_value
    
    # 限制最大延迟
    return min(delay, max_delay)
```

### 4. 通用重试工具函数

```python
def safe_execute(func, default=None, log_error=True):
    """安全执行函数，捕获所有异常并返回默认值
    
    Args:
        func: 要执行的函数（支持lambda）
        default: 异常时返回的默认值
        log_error: 是否记录错误日志
        
    Returns:
        函数执行结果或默认值
        
    Examples:
        result = safe_execute(lambda: int("abc"), default=0)  # 返回 0
        result = safe_execute(lambda: requests.get(url).json(), default={})
    """
    try:
        return func()
    except Exception as e:
        if log_error:
            logger.error(f'safe_execute 捕获异常: {str(e)}', module='retry')
        return default

async def safe_execute_async(func, default=None, log_error=True):
    """异步版本的安全执行函数"""
    try:
        if asyncio.iscoroutinefunction(func):
            return await func()
        else:
            return func()
    except Exception as e:
        if log_error:
            logger.error(f'safe_execute_async 捕获异常: {str(e)}', module='retry')
        return default
```

### 5. 实际应用示例

```python
import aiohttp
import requests
from utils.retry import retry, async_retry, advanced_retry, RetryStrategy

# 示例1：同步HTTP请求重试
@retry(max_attempts=3, delay=1, exceptions=(requests.RequestException,))
def fetch_data(url):
    """获取数据，网络异常时重试"""
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    return response.json()

# 示例2：异步API调用重试  
@async_retry(max_attempts=5, delay=2, exceptions=(aiohttp.ClientError,))
async def async_api_call(url):
    """异步API调用，支持重试"""
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as response:
            response.raise_for_status()
            return await response.json()

# 示例3：数据库操作重试
@advanced_retry(
    max_attempts=3,
    delay=0.5,
    strategy=RetryStrategy.EXPONENTIAL,
    exceptions=(sqlite3.OperationalError, sqlite3.DatabaseError),
    on_retry=lambda attempt, error, delay: print(f"重试第{attempt}次，延迟{delay:.2f}s")
)
def db_operation():
    """数据库操作，数据库锁定时重试"""
    with get_db_connection() as conn:
        return conn.execute("SELECT COUNT(*) FROM tasks").fetchone()

# 示例4：Flickr API调用（实际项目中的使用）
class FlickrAPIClient:
    @async_retry(
        max_attempts=3, 
        delay=1, 
        exceptions=(aiohttp.ClientError, asyncio.TimeoutError)
    )
    async def _make_request(self, url, params):
        """发起API请求，网络错误时自动重试"""
        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params, timeout=30) as response:
                if response.status == 429:  # 限流错误不重试
                    raise RateLimitError("API调用频率超限")
                response.raise_for_status()
                return await response.json()
```

## 经验总结

### 核心优势
1. **使用简单**：通过装饰器一行代码即可添加重试功能
2. **策略灵活**：支持多种延迟策略和自定义参数
3. **异常精确**：可以指定具体的异常类型进行重试
4. **日志完善**：详细记录每次重试的过程和结果
5. **性能友好**：支持异步操作，不阻塞事件循环

### 设计亮点
1. **装饰器工厂模式**：通过参数化装饰器提供灵活配置
2. **异常类型筛选**：避免对不应重试的异常（如参数错误）进行重试
3. **指数退避策略**：避免对服务端造成压力，提升重试成功率
4. **异步兼容性**：正确处理asyncio环境下的延迟和异常

### 适用场景
- **网络请求**：HTTP API调用、文件下载、数据同步
- **数据库操作**：临时锁定、连接超时、事务冲突
- **外部服务调用**：消息队列、缓存服务、第三方API
- **文件操作**：临时文件占用、权限问题、磁盘空间不足

### 最佳实践
1. **异常类型要具体**：避免使用Exception，应指定具体的异常类型
2. **重试次数要合理**：通常3-5次即可，避免过度重试
3. **延迟策略要选择**：网络请求用指数退避，数据库用固定间隔
4. **日志要记录完整**：包含重试原因、次数、延迟时间等信息
5. **熔断机制要考虑**：对于持续失败的服务，应该实现熔断逻辑

### 扩展方向
1. **条件重试**：根据异常消息内容决定是否重试
2. **重试统计**：记录重试成功率，用于监控告警
3. **分布式重试**：结合Redis实现跨实例的重试状态共享
4. **重试回调**：支持重试前后的自定义逻辑（清理、重置状态等）

## 相关页面

