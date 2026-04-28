# yt-dlp并发下载优化与子进程隔离防崩溃 — 代理管理与网络优化

**摘要**：yt-dlp并发下载优化与子进程隔离防崩溃的代理管理与网络优化部分。
**标签**：#编程 #Python #yt-dlp #并发下载 #子进程隔离 #崩溃防护
**创建日期**：2026-04-09
**来源**：从 [[yt-dlp并发下载优化与子进程隔离防崩溃]] 拆分

---

## 代理管理与网络优化

### 智能代理选择器

```python
# core/proxy_manager.py
import asyncio
import aiohttp
import time
import random
import logging
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

@dataclass
class ProxyInfo:
    """代理信息"""
    url: str
    protocol: str  # http, https, socks5
    host: str
    port: int
    username: Optional[str] = None
    password: Optional[str] = None
    response_time: float = 999.0  # 延迟(ms)
    success_rate: float = 0.0     # 成功率
    last_test_time: float = 0.0   # 上次测试时间
    is_active: bool = True        # 是否可用

class ProxyManager:
    """
    代理管理器
    
    功能：
    1. 代理池维护和健康检查
    2. 智能代理选择和负载均衡
    3. 代理性能监控和故障切换
    4. 支持多种代理协议
    """
    
    def __init__(self, test_urls: List[str] = None):
        self.proxies: Dict[str, ProxyInfo] = {}
        self.test_urls = test_urls or [
            "https://httpbin.org/ip",
            "https://api.ipify.org?format=json",
            "https://ifconfig.me/ip"
        ]
        self.test_timeout = 10.0
        self.health_check_interval = 300  # 5分钟
        self.last_health_check = 0.0
    
    def add_proxy(self, proxy_url: str) -> bool:
        """添加代理到池中"""
        try:
            proxy_info = self._parse_proxy_url(proxy_url)
            self.proxies[proxy_url] = proxy_info
            logger.info(f"代理已添加: {proxy_info.host}:{proxy_info.port}")
            return True
        except Exception as e:
            logger.error(f"添加代理失败: {proxy_url}, error={e}")
            return False
    
    def _parse_proxy_url(self, proxy_url: str) -> ProxyInfo:
        """解析代理URL"""
        parsed = urlparse(proxy_url)
        
        return ProxyInfo(
            url=proxy_url,
            protocol=parsed.scheme or "http",
            host=parsed.hostname,
            port=parsed.port or (1080 if parsed.scheme == "socks5" else 8080),
            username=parsed.username,
            password=parsed.password
        )
    
    async def test_proxy_async(self, proxy_info: ProxyInfo) -> Tuple[bool, float]:
        """异步测试单个代理"""
        test_url = random.choice(self.test_urls)
        
        # 构建代理配置
        if proxy_info.protocol.startswith("socks"):
            # aiohttp不直接支持SOCKS，需要额外库
            proxy_url = proxy_info.url
        else:
            proxy_url = proxy_info.url
        
        start_time = time.time()
        
        try:
            timeout = aiohttp.ClientTimeout(total=self.test_timeout)
            
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(test_url, proxy=proxy_url) as response:
                    if response.status == 200:
                        response_time = (time.time() - start_time) * 1000
                        await response.text()  # 确保完全接收响应
                        return True, response_time
                    else:
                        return False, 999.0
        
        except Exception as e:
            logger.debug(f"代理测试失败: {proxy_info.host}:{proxy_info.port}, error={e}")
            return False, 999.0
    
    def test_proxy_sync(self, proxy_info: ProxyInfo) -> Tuple[bool, float]:
        """同步测试单个代理（用于线程池）"""
        import requests
        
        test_url = random.choice(self.test_urls)
        proxies = {
            "http": proxy_info.url,
            "https": proxy_info.url
        }
        
        start_time = time.time()
        
        try:
            response = requests.get(
                test_url,
                proxies=proxies,
                timeout=self.test_timeout,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
            )
            
            if response.status_code == 200:
                response_time = (time.time() - start_time) * 1000
                return True, response_time
            else:
                return False, 999.0
        
        except Exception as e:
            logger.debug(f"代理测试失败: {proxy_info.host}:{proxy_info.port}, error={e}")
            return False, 999.0
    
    def health_check_all_proxies(self) -> Dict[str, bool]:
        """健康检查所有代理"""
        if not self.proxies:
            return {}
        
        current_time = time.time()
        
        # 检查是否需要执行健康检查
        if current_time - self.last_health_check < self.health_check_interval:
            return {url: proxy.is_active for url, proxy in self.proxies.items()}
        
        logger.info(f"开始代理健康检查: {len(self.proxies)}个代理")
        
        results = {}
        
        # 使用线程池并发测试
        with ThreadPoolExecutor(max_workers=10) as executor:
            future_to_proxy = {
                executor.submit(self.test_proxy_sync, proxy): url
                for url, proxy in self.proxies.items()
            }
            
            for future in as_completed(future_to_proxy):
                proxy_url = future_to_proxy[future]
                proxy_info = self.proxies[proxy_url]
                
                try:
                    success, response_time = future.result()
                    
                    # 更新代理信息
                    proxy_info.last_test_time = current_time
                    proxy_info.response_time = response_time
                    proxy_info.is_active = success
                    
                    # 更新成功率（指数移动平均）
                    if success:
                        proxy_info.success_rate = proxy_info.success_rate * 0.8 + 0.2
                    else:
                        proxy_info.success_rate = proxy_info.success_rate * 0.8
                    
                    results[proxy_url] = success
                    
                    logger.debug(f"代理测试: {proxy_info.host}:{proxy_info.port}, "
                               f"成功={success}, 延迟={response_time:.0f}ms")
                
                except Exception as e:
                    logger.error(f"代理测试异常: {proxy_url}, error={e}")
                    proxy_info.is_active = False
                    results[proxy_url] = False
        
        self.last_health_check = current_time
        
        active_count = sum(1 for r in results.values() if r)
        logger.info(f"代理健康检查完成: {active_count}/{len(results)}个可用")
        
        return results
    
    def get_best_proxy(self, exclude_proxies: List[str] = None) -> Optional[str]:
        """获取最佳代理"""
        exclude_proxies = exclude_proxies or []
        
        # 先执行健康检查
        self.health_check_all_proxies()
        
        # 筛选可用代理
        available_proxies = [
            (url, proxy) for url, proxy in self.proxies.items()
            if proxy.is_active and url not in exclude_proxies
        ]
        
        if not available_proxies:
            return None
        
        # 按性能评分排序（综合延迟和成功率）
        def calculate_score(proxy_info: ProxyInfo) -> float:
            # 评分 = 成功率权重 - 延迟惩罚
            return proxy_info.success_rate * 100 - proxy_info.response_time / 10
        
        best_proxy = max(available_proxies, key=lambda x: calculate_score(x[1]))
        
        logger.debug(f"选择最佳代理: {best_proxy[1].host}:{best_proxy[1].port}, "
                    f"成功率={best_proxy[1].success_rate:.2f}, "
                    f"延迟={best_proxy[1].response_time:.0f}ms")
        
        return best_proxy[0]
    
    def get_random_proxy(self, exclude_proxies: List[str] = None) -> Optional[str]:
        """获取随机可用代理"""
        exclude_proxies = exclude_proxies or []
        
        available_proxies = [
            url for url, proxy in self.proxies.items()
            if proxy.is_active and url not in exclude_proxies
        ]
        
        if not available_proxies:
            return None
        
        return random.choice(available_proxies)
    
    def record_proxy_performance(self, proxy_url: str, success: bool, response_time: float = None):
        """记录代理性能"""
        if proxy_url not in self.proxies:
            return
        
        proxy_info = self.proxies[proxy_url]
        
        # 更新成功率
        if success:
            proxy_info.success_rate = min(proxy_info.success_rate * 0.9 + 0.1, 1.0)
        else:
            proxy_info.success_rate = proxy_info.success_rate * 0.9
            proxy_info.is_active = proxy_info.success_rate > 0.3  # 成功率低于30%标记为不可用
        
        # 更新响应时间
        if response_time is not None:
            if proxy_info.response_time == 999.0:
                proxy_info.response_time = response_time
            else:
                proxy_info.response_time = proxy_info.response_time * 0.8 + response_time * 0.2
    
    def get_proxy_stats(self) -> Dict[str, Any]:
        """获取代理统计信息"""
        if not self.proxies:
            return {"message": "无代理配置"}
        
        total_proxies = len(self.proxies)
        active_proxies = sum(1 for p in self.proxies.values() if p.is_active)
        
        # 按性能排序
        sorted_proxies = sorted(
            self.proxies.items(),
            key=lambda x: (x[1].is_active, x[1].success_rate, -x[1].response_time),
            reverse=True
        )
        
        proxy_list = []
        for url, proxy in sorted_proxies:
            proxy_list.append({
                "host": f"{proxy.host}:{proxy.port}",
                "protocol": proxy.protocol,
                "is_active": proxy.is_active,
                "success_rate": f"{proxy.success_rate:.2f}",
                "response_time": f"{proxy.response_time:.0f}ms" if proxy.response_time < 999 else "超时",
                "last_test": time.strftime("%H:%M:%S", time.localtime(proxy.last_test_time)) if proxy.last_test_time > 0 else "未测试"
            })
        
        return {
            "总代理数": total_proxies,
            "可用代理数": active_proxies,
            "可用率": f"{active_proxies / total_proxies * 100:.1f}%" if total_proxies > 0 else "0%",
            "代理列表": proxy_list
        }

# 全局代理管理器实例
proxy_manager = ProxyManager()
```


## 相关页面
- [[yt-dlp并发下载优化与子进程隔离防崩溃]] — 总览