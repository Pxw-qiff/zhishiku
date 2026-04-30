---
title: 多Key渠道管理与故障隔离
category: 项目经验
direction: AI项目
project: MindAPI
tags:
  - 多Key管理
  - 故障隔离
  - 轮询策略
  - 状态管理
scenes:
  - 单渠道多API Key
  - Key级别故障隔离
  - 轮询/随机选择
pitfalls:
  - 所有Key禁用导致渠道不可用
  - Key状态同步延迟
capabilities:
  - 单渠道多Key轮询/随机
  - Key级别自动禁用
complexity: ⭐⭐
created: 2026-04-10
---

# 多Key渠道管理与故障隔离

## 问题背景

AI API 网关需要支持单渠道多 API Key：

1. **负载分散**：多个 Key 分担请求，避免单 Key 限速
2. **故障隔离**：单个 Key 失效不影响整体服务
3. **灵活配置**：支持随机/轮询选择策略
4. **状态管理**：跟踪每个 Key 的启用/禁用状态

## 数据模型

```go
// model/channel.go

type Channel struct {
    Id          int     `json:"id" gorm:"primaryKey"`
    Name        string  `json:"name"`
    Type        int     `json:"type"`
    Key         string  `json:"key"`          // 单 Key 或多 Key（换行分隔）
    BaseURL     string  `json:"base_url"`
    Status      int     `json:"status"`
    
    // 多 Key 扩展信息
    ChannelInfo ChannelInfo `json:"channel_info" gorm:"-"`
}

type ChannelInfo struct {
    IsMultiKey      bool           `json:"is_multi_key"`
    MultiKeyMode    string         `json:"multi_key_mode"`    // "random" 或 "polling"
    Keys            []string       `json:"-"`                 // 所有 Key 列表
    KeyStatuses     map[int]int    `json:"key_statuses"`      // Key 索引 -> 状态
    CurrentKeyIndex int            `json:"current_key_index"` // 当前轮询索引
}
```

## Key 解析与初始化

```go
func (c *Channel) ParseKeys() {
    if c.Key == "" {
        c.ChannelInfo.IsMultiKey = false
        return
    }
    
    // 按换行分隔
    keys := strings.Split(c.Key, "\n")
    
    // 清理空白
    var validKeys []string
    for _, k := range keys {
        k = strings.TrimSpace(k)
        if k != "" {
            validKeys = append(validKeys, k)
        }
    }
    
    if len(validKeys) <= 1 {
        c.ChannelInfo.IsMultiKey = false
        c.ChannelInfo.Keys = validKeys
        return
    }
    
    c.ChannelInfo.IsMultiKey = true
    c.ChannelInfo.Keys = validKeys
    
    // 初始化状态（默认全部启用）
    if c.ChannelInfo.KeyStatuses == nil {
        c.ChannelInfo.KeyStatuses = make(map[int]int)
        for i := range validKeys {
            c.ChannelInfo.KeyStatuses[i] = common.ChannelStatusEnabled
        }
    }
}
```

## Key 选择策略

### 获取下一个可用 Key

```go
func (c *Channel) GetNextEnabledKey() (string, int, *types.NewAPIError) {
    c.ParseKeys()
    
    if !c.ChannelInfo.IsMultiKey {
        // 单 Key 模式
        if len(c.ChannelInfo.Keys) == 0 {
            return "", -1, types.NewError(errors.New("no key available"), types.ErrorCodeNoKeyAvailable)
        }
        return c.ChannelInfo.Keys[0], 0, nil
    }
    
    // 多 Key 模式
    switch c.ChannelInfo.MultiKeyMode {
    case "polling":
        return c.getNextKeyByPolling()
    default: // "random"
        return c.getNextKeyByRandom()
    }
}
```

### 随机选择

```go
func (c *Channel) getNextKeyByRandom() (string, int, *types.NewAPIError) {
    // 收集所有启用的 Key
    var enabledKeys []struct {
        Key   string
        Index int
    }
    
    for i, key := range c.ChannelInfo.Keys {
        status := c.ChannelInfo.KeyStatuses[i]
        if status == common.ChannelStatusEnabled {
            enabledKeys = append(enabledKeys, struct {
                Key   string
                Index int
            }{key, i})
        }
    }
    
    if len(enabledKeys) == 0 {
        return "", -1, types.NewError(errors.New("all keys disabled"), types.ErrorCodeNoKeyAvailable)
    }
    
    // 随机选择
    selected := enabledKeys[rand.Intn(len(enabledKeys))]
    return selected.Key, selected.Index, nil
}
```

### 轮询选择

```go
func (c *Channel) getNextKeyByPolling() (string, int, *types.NewAPIError) {
    totalKeys := len(c.ChannelInfo.Keys)
    if totalKeys == 0 {
        return "", -1, types.NewError(errors.New("no key available"), types.ErrorCodeNoKeyAvailable)
    }
    
    // 从当前索引开始，找到下一个启用的 Key
    startIndex := c.ChannelInfo.CurrentKeyIndex
    
    for i := 0; i < totalKeys; i++ {
        index := (startIndex + i) % totalKeys
        status := c.ChannelInfo.KeyStatuses[index]
        
        if status == common.ChannelStatusEnabled {
            // 更新轮询索引
            c.ChannelInfo.CurrentKeyIndex = (index + 1) % totalKeys
            return c.ChannelInfo.Keys[index], index, nil
        }
    }
    
    return "", -1, types.NewError(errors.New("all keys disabled"), types.ErrorCodeNoKeyAvailable)
}
```

## Key 状态管理

### 禁用单个 Key

```go
func (c *Channel) DisableKey(keyIndex int) error {
    if keyIndex < 0 || keyIndex >= len(c.ChannelInfo.Keys) {
        return errors.New("invalid key index")
    }
    
    c.ChannelInfo.KeyStatuses[keyIndex] = common.ChannelStatusDisabled
    
    // 持久化状态
    return c.saveKeyStatuses()
}

func (c *Channel) saveKeyStatuses() error {
    // 将状态序列化到数据库
    statusJson, err := common.Marshal(c.ChannelInfo.KeyStatuses)
    if err != nil {
        return err
    }
    
    return model.DB.Model(&Channel{}).
        Where("id = ?", c.Id).
        Update("key_statuses", string(statusJson)).Error
}
```

### 启用单个 Key

```go
func (c *Channel) EnableKey(keyIndex int) error {
    if keyIndex < 0 || keyIndex >= len(c.ChannelInfo.Keys) {
        return errors.New("invalid key index")
    }
    
    c.ChannelInfo.KeyStatuses[keyIndex] = common.ChannelStatusEnabled
    return c.saveKeyStatuses()
}
```

### 检查是否有可用 Key

```go
func (c *Channel) HasEnabledKey() bool {
    c.ParseKeys()
    
    if !c.ChannelInfo.IsMultiKey {
        return len(c.ChannelInfo.Keys) > 0
    }
    
    for i := range c.ChannelInfo.Keys {
        if c.ChannelInfo.KeyStatuses[i] == common.ChannelStatusEnabled {
            return true
        }
    }
    
    return false
}
```

## 自动禁用

当 Key 频繁报错时自动禁用：

```go
func RecordKeyError(channelId, keyIndex int) {
    key := fmt.Sprintf("key_error:%d:%d", channelId, keyIndex)
    
    // 增加错误计数
    count, _ := common.RDB.Incr(context.Background(), key).Result()
    common.RDB.Expire(context.Background(), key, time.Hour)
    
    // 超过阈值自动禁用
    threshold := getAutoBanThreshold()
    if count >= int64(threshold) {
        channel, _ := model.CacheGetChannel(channelId)
        if channel != nil && channel.GetAutoBan() {
            channel.DisableKey(keyIndex)
            logger.Warn("key auto-banned",
                "channel", channelId,
                "keyIndex", keyIndex,
                "errorCount", count,
            )
        }
    }
}
```

## 在中继中使用

```go
func SetupContextForSelectedChannel(c *gin.Context, channel *model.Channel, modelName string) *types.NewAPIError {
    // 获取下一个可用 Key
    key, index, apiError := channel.GetNextEnabledKey()
    if apiError != nil {
        return apiError
    }
    
    // 设置上下文
    common.SetContextKey(c, constant.ContextKeyChannelKey, key)
    
    if channel.ChannelInfo.IsMultiKey {
        common.SetContextKey(c, constant.ContextKeyChannelIsMultiKey, true)
        common.SetContextKey(c, constant.ContextKeyChannelMultiKeyIndex, index)
    } else {
        common.SetContextKey(c, constant.ContextKeyChannelIsMultiKey, false)
    }
    
    return nil
}
```

## 错误处理与重试

```go
func handleChannelError(c *gin.Context, err error) {
    isMultiKey := common.GetContextKeyBool(c, constant.ContextKeyChannelIsMultiKey)
    
    if isMultiKey {
        keyIndex := common.GetContextKeyInt(c, constant.ContextKeyChannelMultiKeyIndex)
        channelId := common.GetContextKeyInt(c, constant.ContextKeyChannelId)
        
        // 记录 Key 级别错误
        RecordKeyError(channelId, keyIndex)
    }
    
    // 继续重试逻辑...
}
```

## 管理接口

### 获取 Key 状态列表

```go
func GetChannelKeyStatuses(channelId int) ([]KeyStatus, error) {
    channel, err := model.GetChannelById(channelId, true)
    if err != nil {
        return nil, err
    }
    
    channel.ParseKeys()
    
    var statuses []KeyStatus
    for i, key := range channel.ChannelInfo.Keys {
        statuses = append(statuses, KeyStatus{
            Index:  i,
            Key:    maskKey(key), // 脱敏
            Status: channel.ChannelInfo.KeyStatuses[i],
        })
    }
    
    return statuses, nil
}

func maskKey(key string) string {
    if len(key) <= 8 {
        return "****"
    }
    return key[:4] + "****" + key[len(key)-4:]
}
```

## 常见陷阱

### 1. 所有 Key 禁用

**问题**：所有 Key 都被自动禁用，渠道完全不可用

**解决**：设置最小可用 Key 数量，或定期自动恢复

### 2. Key 状态同步延迟

**问题**：分布式环境下 Key 状态更新延迟

**解决**：使用 Redis 缓存状态，或采用最终一致性

### 3. 轮询索引竞争

**问题**：并发请求时轮询索引不准确

**解决**：使用原子操作或接受近似轮询

## 相关文档

- [[MindAPI-项目全景与核心架构]]
- [[渠道选择与智能负载均衡]]
