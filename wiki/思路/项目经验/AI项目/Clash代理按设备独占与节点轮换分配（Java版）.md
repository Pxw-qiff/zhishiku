---
title: Clash代理按设备独占与节点轮换分配（Java版）
category: 项目经验
direction: AI项目
project: Live-Recording-System
tags:
  - Clash
  - 代理管理
  - Redis
  - HTTP连接泄漏
  - 设备隔离
  - 节点轮换
  - CRC32
scenes:
  - 多浏览器并发访问抖音时每个实例需要独立的代理IP防止冲突
  - 需要通过Clash API动态管理和切换代理节点
  - 高频HTTP请求场景下防止端口资源耗尽
pitfalls:
  - HttpUtil高频调用不关闭响应对象导致BindException端口耗尽
  - Keep-Alive在短连接高频场景累积TIME_WAIT状态
  - 节点占用的Redis Key未设expire导致永久残留
  - 订阅ID冲突导致多实例互相覆盖节点分配
created: 2026-04-12
complexity: ⭐⭐⭐⭐
capabilities:
  - Redis数据结构与缓存策略
---

# Clash代理按设备独占与节点轮换分配（Java版）

## 业务背景

系统并发运行多个浏览器实例（最多15个）同时访问抖音直播间。如果所有浏览器共用同一个代理IP，抖音会识别为同一个用户的异常行为并触发封禁；如果每次请求都随机切换代理，不同浏览器实例会互相干扰（浏览器A正在用节点X，浏览器B也切换到X，A立即失效）。

因此设计了**设备独占节点池**方案：每个浏览器实例（"设备"）预先从 Clash 节点列表中占用3个专属节点，在这3个节点间循环轮换使用，不同设备使用不同的节点，完全隔离。

> 注意：此处"设备"不是物理机器，而是浏览器实例的逻辑标识（如 `check-browser-0`、`check-browser-1`）。

与 [[clash-代理轮换机制深度分析]]（Flickr项目，Python/aiohttp实现）的区别：Flickr版是全局轮换，本版是设备级独占；实现语言、并发模型、去重策略完全不同。

## Clash API 交互

Clash 通过 External Controller 暴露 REST API，默认端口 9090（可配置）：

```
GET  http://127.0.0.1:9090/proxies/{proxyGroup}  → 获取代理组的节点列表
PUT  http://127.0.0.1:9090/proxies/{proxyGroup}  → 切换代理组到指定节点
GET  http://127.0.0.1:9090/proxies/{proxyGroup}/delay → 测试节点延迟
```

### 端口自动探测（启动时检测）

Clash API 端口不固定，系统启动时自动探测常用端口：

```java
private static final int[] COMMON_PORTS = {9090, 7890, 8888, 8080, 10090};

public int detectClashApiPort() {
    for (int port : COMMON_PORTS) {
        HttpResponse response = null;
        try {
            response = HttpRequest.get("http://127.0.0.1:" + port + "/version")
                .setConnectionTimeout(2000)
                .setReadTimeout(3000)
                .keepAlive(false)   // 关键：禁用Keep-Alive，防止端口积累
                .execute();
            if (response.getStatus() == 200) {
                log.info("检测到Clash API端口: {}", port);
                return port;
            }
        } catch (Exception e) {
            // 端口不可用，继续下一个
        } finally {
            if (response != null) {
                try { response.close(); } catch (Exception ignored) {}
            }
        }
    }
    throw new RuntimeException("未找到Clash API端口，请检查Clash是否运行");
}
```

## 节点分配核心逻辑

### Redis 数据结构

```
Key: clash:device:nodes:{deviceId}    → Set类型，存储设备占用的节点名称（3个）
Key: clash:device:current:{deviceId}  → String类型，存储设备当前使用的节点
Key: clash:nodes:available            → List类型，缓存可用节点列表（JSON格式）
TTL: deviceNodesExpireMinutes (默认60分钟，到期自动释放)
```

### assignNodeForDevice - 主入口

```java
public String assignNodeForDevice(String deviceId) {
    // 1. 查询设备是否已占用节点
    Set<String> occupiedNodes = getDeviceOccupiedNodes(deviceId);

    if (occupiedNodes == null || occupiedNodes.isEmpty()) {
        // 2a. 未占用（首次 or 已过期）：重新占用3个节点
        occupiedNodes = occupyNodesForDevice(deviceId);
        if (occupiedNodes == null || occupiedNodes.isEmpty()) {
            return "DIRECT";  // 无可用节点，降级为直连
        }
        // 使用第一个节点
        String firstNode = occupiedNodes.iterator().next();
        setDeviceCurrentNode(deviceId, firstNode);
        return switchToNode(firstNode) ? firstNode : "DIRECT";

    } else {
        // 2b. 已占用：在3个节点中轮换到下一个
        String nextNode = getNextNodeInRotation(deviceId, occupiedNodes);
        if (nextNode == null) return "DIRECT";
        return switchToNode(nextNode) ? nextNode : "DIRECT";
    }
}
```

### occupyNodesForDevice - 随机抢占3个节点

```java
private Set<String> occupyNodesForDevice(String deviceId) {
    // 强制清除缓存，确保获取最新节点列表（含最新黑名单过滤）
    stringRedisTemplate.delete(availableNodesKey);

    List<ClashNodeDTO> availableNodes = getAvailableNodes(false);
    if (availableNodes == null || availableNodes.isEmpty()) return null;

    // 随机打乱，实现负载均衡
    Collections.shuffle(availableNodes);

    int nodesToOccupy = Math.min(clashConfig.getNodesPerDevice(), availableNodes.size());
    Set<String> selectedNodes = new LinkedHashSet<>();

    for (ClashNodeDTO node : availableNodes) {
        if (selectedNodes.size() >= nodesToOccupy) break;
        // 双重保险：再次检查黑名单（防止缓存更新前漏过）
        if (!isExcludedNode(node.getName())) {
            selectedNodes.add(node.getName());
        }
    }

    if (selectedNodes.isEmpty()) return null;

    // 存入Redis（Set类型），设置过期时间
    String deviceNodesKey = getDeviceNodesKey(deviceId);
    stringRedisTemplate.delete(deviceNodesKey);
    for (String nodeName : selectedNodes) {
        stringRedisTemplate.opsForSet().add(deviceNodesKey, nodeName);
    }
    stringRedisTemplate.expire(deviceNodesKey,
        clashConfig.getDeviceNodesExpireMinutes(), TimeUnit.MINUTES);

    return selectedNodes;
}
```

### getNextNodeInRotation - 避免连续使用同一节点

```java
private String getNextNodeInRotation(String deviceId, Set<String> occupiedNodes) {
    String currentNode = getDeviceCurrentNode(deviceId);

    List<String> nodeList = new ArrayList<>(occupiedNodes);
    if (currentNode == null) {
        String next = nodeList.get(0);
        setDeviceCurrentNode(deviceId, next);
        return next;
    }

    int currentIndex = nodeList.indexOf(currentNode);
    // 找不到当前节点（可能已过期或被删除），取第一个
    if (currentIndex == -1) {
        String next = nodeList.get(0);
        setDeviceCurrentNode(deviceId, next);
        return next;
    }

    // 轮换到下一个（循环）
    int nextIndex = (currentIndex + 1) % nodeList.size();
    String next = nodeList.get(nextIndex);
    setDeviceCurrentNode(deviceId, next);
    return next;
}
```

## 订阅ID的生成（防多实例冲突）

Clash 订阅管理需要唯一ID。系统使用 CRC32 哈希自动生成，基于机器标识：

```java
private String generateSubscriptionId() {
    String machineId = getMachineId();  // hostname + MAC地址
    CRC32 crc32 = new CRC32();
    crc32.update(machineId.getBytes(StandardCharsets.UTF_8));
    return "sub-" + Long.toHexString(crc32.getValue());
    // 示例输出: sub-4a3f8c2b
}
```

多台机器部署时，每台机器的 CRC32 值不同，不会互相覆盖订阅配置。

## 节点黑名单过滤

部分节点（如"流量"、"套餐"、官方服务节点）不是真实的代理节点，需要排除：

```java
private boolean isExcludedNode(String nodeName) {
    if (clashConfig.getExcludedNodes() == null) return false;
    for (String excluded : clashConfig.getExcludedNodes()) {
        // 精确匹配（不区分大小写，去除两端空格）
        if (nodeName.trim().equalsIgnoreCase(excluded.trim())) {
            return true;
        }
    }
    return false;
}
```

配置示例（`application.yml`）：

```yaml
clash:
  excluded-nodes:
    - "流量"
    - "套餐"
    - "官网"
    - "DIRECT"
    - "REJECT"
  nodes-per-device: 3
  device-nodes-expire-minutes: 60
  nodes-cache-minutes: 5
```

## 踩坑记录

### 坑1：HttpUtil 高频调用不关闭响应，端口耗尽崩溃（BUG-016）

**现象**：系统运行数小时后报 `java.net.BindException: Address already in use`，无法建立新的 HTTP 连接，代理切换功能完全失效。

**根因分析**：
1. `ClashProxyService` 中 5 个方法都频繁调用 Hutool 的 `HttpRequest`
2. HTTP 1.1 默认 `Keep-Alive`，连接复用时底层 TCP 连接不立即释放
3. 关闭时进入 `TIME_WAIT` 状态，默认持续 2 分钟
4. 高频调用（每次核查都触发）积累大量 `TIME_WAIT` 连接，耗尽本机端口（默认约 28000 个）

**修复方案**（5个方法统一处理）：

```java
// 修复前（错误）
String result = HttpRequest.get(url).execute().body();

// 修复后（正确）
HttpResponse response = null;
try {
    response = HttpRequest.get(url)
        .keepAlive(false)              // 禁用Keep-Alive，每次新建连接
        .setConnectionTimeout(2000)    // 连接超时
        .setReadTimeout(3000)          // 读取超时
        .execute();
    return response.body();
} finally {
    if (response != null) {
        try { response.close(); } catch (Exception e) {
            log.debug("关闭HTTP连接异常（可忽略）", e);
        }
    }
}
```

涉及方法：`detectClashApiPort()`、`detectProxyGroup()`、`getAvailableNodes()`、`switchToNode()`、`getCurrentNode()`。

**相关知识**：
- **TIME_WAIT**：TCP 连接关闭后，端口保持 TIME_WAIT 状态约 2 分钟，防止旧数据包影响新连接
- **端口范围**：Linux 默认可用端口 32768-60999（约 28000 个），Windows 默认 49152-65535（约 16000 个）
- **监控命令**：`netstat -an | grep TIME_WAIT | wc -l`

---

### 坑2：设备节点 Redis Key 未设 expire 导致永久残留

**现象**：程序重启后，旧设备ID的节点分配依然存在（因为Redis Key没有过期），新启动的浏览器实例可能得到已失效的节点占用。

**修复**：所有设备节点相关的 Redis Key 都必须设置过期时间：

```java
// 设备占用的节点Set：60分钟过期
stringRedisTemplate.expire(deviceNodesKey, 60, TimeUnit.MINUTES);

// 设备当前节点String：同样60分钟过期
stringRedisTemplate.expire(deviceCurrentKey, 60, TimeUnit.MINUTES);
```

---

### 坑3：节点列表缓存导致黑名单更新不生效

**现象**：在 `application.yml` 中新增黑名单节点后，系统仍然分配到被禁节点，要等缓存过期后才生效。

**修复**：每次 `occupyNodesForDevice()` 时强制清除节点列表缓存，确保使用最新黑名单：

```java
// 每次分配前强制清缓存（牺牲少量性能换取配置即时生效）
stringRedisTemplate.delete(availableNodesKey);
List<ClashNodeDTO> availableNodes = getAvailableNodes(false);
```

## 复用价值

1. **设备级资源独占模式**：任何需要多个并发实体使用共享资源池（代理IP/账号/证书）的场景，都可以套用"设备占用N个资源 + 在占用的资源中轮换"的模式，既防冲突又防单点依赖。

2. **HttpUtil 高频调用规范**：Hutool/OkHttp 等 HTTP 客户端在高频请求场景必须手动关闭响应对象，并禁用 Keep-Alive，否则会导致端口耗尽。这是所有使用 HTTP 客户端的长期运行服务的通用陷阱。

3. **Redis TTL 兜底**：所有存储"运行时状态"的 Redis Key（非配置数据）都必须设置 TTL，防止进程重启后残留状态影响新一轮逻辑。
