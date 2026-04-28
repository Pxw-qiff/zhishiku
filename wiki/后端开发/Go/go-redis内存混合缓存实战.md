# Go Redis内存混合缓存实战

**摘要**：> 来源项目：AI API 网关（Go），需要一套缓存方案同时支持 Redis 分布式部署和单机内存部署，且能运行时动态切换。
**标签**：#缓存降级 #Redis #泛型 #混合缓存
**创建日期**：2026-04-09

---

# Go Redis 内存混合缓存实战

> 来源项目：AI API 网关（Go），需要一套缓存方案同时支持 Redis 分布式部署和单机内存部署，且能运行时动态切换。

## 问题场景

项目支持两种部署模式：
- **分布式部署**：多实例共享 Redis 缓存
- **单机部署**：无 Redis，使用进程内内存缓存

**核心需求**：业务代码不关心底层是 Redis 还是内存，缓存接口统一、切换透明。

## 架构设计

```
业务代码
   │
   ▼
┌────────────────────────────────┐
│     HybridCache[V any]         │
│                                │
│   redisOn() ───► Redis Client  │  ← 分布式模式
│       │                        │
│       └── false                │
│           │                    │
│           ▼                    │
│     memCache() ──► hot.Cache   │  ← 单机模式（LRU/LFU）
│                                │
│   Namespace → "affinity:v1:"   │  ← 键隔离
│   ValueCodec → Encode/Decode   │  ← 序列化
└────────────────────────────────┘
```

## 核心经验

### 1. 泛型接口——类型安全的缓存抽象

```go
type HybridCache[V any] struct {
    ns           Namespace
    redis        *redis.Client
    redisCodec   ValueCodec[V]
    redisEnabled func() bool    // 运行时判断是否启用 Redis
    memOnce      sync.Once
    memInit      func() *hot.HotCache[string, V]
    mem          *hot.HotCache[string, V]
}
```

**经验要点**：
- Go 1.18+ 泛型让缓存值类型安全：`HybridCache[int]`、`HybridCache[UserInfo]`
- `redisEnabled func() bool` 是函数引用而非静态值——可以运行时动态切换
- `memOnce + memInit` 延迟初始化内存缓存，不用 Redis 时才创建

### 2. 透明降级的 Get/Set

```go
func (c *HybridCache[V]) Get(key string) (value V, found bool, err error) {
    full := c.ns.FullKey(key)
    if c.redisOn() {
        ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
        defer cancel()
        raw, e := c.redis.Get(ctx, full).Result()
        if e == nil {
            return c.redisCodec.Decode(raw)
        }
        if errors.Is(e, redis.Nil) {
            return zero, false, nil  // 未找到不是错误
        }
        return zero, false, e
    }
    return c.memCache().Get(full)
}
```

**经验要点**：
- 每次操作都检查 `redisOn()`——支持运行时切换，无需重启
- Redis 操作带 2 秒超时保护，防止 Redis 连接问题拖垮请求
- `redis.Nil` 区分"缓存未命中"和"Redis错误"，语义清晰

### 3. 命名空间隔离

```go
type Namespace struct {
    Prefix  string  // 如 "affinity"
    Version string  // 如 "v1"
}

func (n Namespace) FullKey(key string) string {
    return n.Prefix + ":" + n.Version + ":" + key
}

func (n Namespace) MatchPattern() string {
    return n.Prefix + ":" + n.Version + ":*"
}
```

**经验要点**：
- `Prefix:Version:Key` 三段式命名：不同业务隔离 + 版本升级不冲突
- `MatchPattern()` 支持 SCAN 扫描同类键，用于批量清理
- Redis 和内存共用同一个命名空间逻辑，键格式一致

### 4. 编解码器抽象

```go
type ValueCodec[V any] interface {
    Encode(v V) (string, error)
    Decode(raw string) (V, error)
}
```

**经验要点**：
- 简单类型（int、string）用 strconv 实现，零拷贝
- 复杂类型（struct）用 JSON 编解码
- 接口抽象让调用方控制序列化策略，框架不做假设

### 5. Pipeline 批量删除

```go
func (c *HybridCache[V]) DeleteMany(keys []string) (map[string]bool, error) {
    if c.redisOn() {
        pipe := c.redis.Pipeline()
        cmds := make([]*redis.IntCmd, 0, len(fullKeys))
        for _, k := range fullKeys {
            cmds = append(cmds, pipe.Unlink(ctx, k))  // UNLINK 非阻塞删除
        }
        pipe.Exec(ctx)
        // 逐个检查结果
    }
    return c.memCache().DeleteMany(fullKeys), nil
}
```

**经验要点**：
- 用 `UNLINK` 代替 `DEL`——UNLINK 是非阻塞的，大 key 删除不卡 Redis 主线程
- Pipeline 批量提交减少网络往返
- 超时保护：SCAN 30秒、DEL 10秒、普通读写 2秒，分级超时

### 6. 按前缀清理

```go
func (c *HybridCache[V]) DeleteByPrefix(prefix string) (int, error) {
    fullPrefix := c.ns.FullKey(prefix) + ":"
    if c.redisOn() {
        keys, _ := c.scanKeys(fullPrefix + "*")  // SCAN 扫描
        return c.DeleteMany(keys)
    }
    // 内存模式：遍历过滤
    allKeys := c.memCache().Keys()
    for _, k := range allKeys {
        if strings.HasPrefix(k, fullPrefix) { ... }
    }
}
```

**经验要点**：按前缀删除是缓存失效的常见需求（如用户登出清理所有会话），SCAN + Pipeline 组合高效安全。

## 设计要点总结

| 设计点 | 选择 | 理由 |
|--------|------|------|
| 泛型 vs interface{} | 泛型 `[V any]` | 编译时类型安全 |
| 切换时机 | 每次操作检查 | 运行时无缝切换 |
| 内存缓存初始化 | sync.Once 延迟 | 不用时零开销 |
| Redis 删除 | UNLINK | 非阻塞，大key友好 |
| 超时控制 | 分级超时 | 读写2s/SCAN30s/DEL10s |
| 键格式 | Namespace隔离 | 多业务共存+版本升级 |

## 适用场景

- 需要同时支持单机和分布式部署的项目
- Redis 可能不可用时需要优雅降级的场景
- 多业务共享同一 Redis 实例需要键隔离
- Go 泛型缓存封装的参考实现

## 相关页面

