# Go SSE流式响应并发安全实战

**摘要**：> 来源项目：AI API 网关（Go + Gin），代理40+上游AI提供商，核心需求是将上游SSE流安全地转发给客户端。
**标签**：#SSE #goroutine #流式响应 #并发安全
**创建日期**：2026-04-09

---

# Go SSE 流式响应并发安全实战

> 来源项目：AI API 网关（Go + Gin），代理40+上游AI提供商，核心需求是将上游SSE流安全地转发给客户端。

## 问题场景

AI 对话接口需要实时流式返回 token，后端作为代理需要：
1. 从上游读取 SSE 流（`data: {...}\n\n`）
2. 解析每一行、转换格式
3. 转发给客户端
4. 处理超时、客户端断连、上游异常等边界情况

**核心难点**：读取、写入、心跳三个并发任务共享同一个 HTTP 响应写入器，不加保护会 panic 或乱序。

## 架构设计

```
┌──────────────┐     dataChan      ┌──────────────┐
│  Scanner     │ ──────────────►   │  DataHandler  │
│  Goroutine   │   chan string     │  Goroutine    │
│  (读上游SSE) │                   │  (格式转换+写) │
└──────────────┘                   └──────────────┘
                                          │
       ┌──────────────┐              writeMutex
       │  Ping        │ ─────────────────┤
       │  Goroutine   │                  ▼
       │  (心跳保活)  │           HTTP Response Writer
       └──────────────┘
               │
          stopChan ◄──── 主循环 select（超时/完成/断连）
```

## 核心经验

### 1. 三层 goroutine 职责分离

```go
// Scanner goroutine: 只负责读取上游 SSE，发送到 dataChan
common.RelayCtxGo(ctx, func() {
    defer func() {
        close(dataChan)  // 关闭 channel 通知消费者
        wg.Done()
        if r := recover(); r != nil {
            logger.LogError(c, fmt.Sprintf("scanner goroutine panic: %v", r))
        }
        common.SafeSendBool(stopChan, true)  // 通知主循环退出
    }()
    for scanner.Scan() {
        // ... 解析 SSE 行，发送到 dataChan
    }
})

// DataHandler goroutine: 消费 dataChan，加锁写入响应
gopool.Go(func() {
    defer func() { wg.Done(); common.SafeSendBool(stopChan, true) }()
    for data := range dataChan {
        writeMutex.Lock()
        success := dataHandler(data)
        writeMutex.Unlock()
        if !success { return }
    }
})

// Ping goroutine: 定时发送心跳，同样加锁写入
gopool.Go(func() {
    for {
        select {
        case <-pingTicker.C:
            writeMutex.Lock()
            err := PingData(c)
            writeMutex.Unlock()
        case <-stopChan:
            return
        }
    }
})
```

**经验要点**：
- `writeMutex` 保护所有对 HTTP 响应的写入操作，避免并发写入 panic
- `dataChan` 带缓冲（容量10），解耦读写速度差异
- `stopChan` 使用带缓冲 channel（容量3），多个发送方不会阻塞

### 2. 优雅退出的多信号协调

```go
// 主循环：三路 select 等待退出信号
select {
case <-ticker.C:
    logger.LogError(c, "streaming timeout")  // 上游超时
case <-stopChan:
    logger.LogInfo(c, "streaming finished")  // 正常完成
case <-c.Request.Context().Done():
    logger.LogInfo(c, "client disconnected") // 客户端断连
}
```

**经验要点**：
- 每收到一行数据就 `ticker.Reset(streamingTimeout)` 重置超时
- `defer` 中先通知 stopChan → 停止 ticker/pingTicker → `wg.Wait()` 等待 goroutine 退出 → 兜底5秒超时
- 每个 goroutine 都有 `recover()` 防止 panic 连锁崩溃

### 3. SafeSend 避免 channel 发送 panic

```go
// 多个 goroutine 都可能向 stopChan 发送，使用 SafeSend 避免发送到已关闭 channel
func SafeSendBool(ch chan bool, val bool) {
    defer func() { recover() }()
    select {
    case ch <- val:
    default:
    }
}
```

**经验要点**：`select + default` 非阻塞发送 + `recover()` 双保险，这是 Go 并发编程中非常实用的模式。

### 4. 可配置的缓冲区大小

```go
const (
    InitialScannerBufferSize    = 64 << 10  // 64KB 初始缓冲
    DefaultMaxScannerBufferSize = 64 << 20  // 64MB 最大缓冲
)

// 支持环境变量 STREAM_SCANNER_MAX_BUFFER_MB 配置
scanner.Buffer(make([]byte, InitialScannerBufferSize), getScannerBufferSize())
```

**经验要点**：AI 模型可能返回 base64 图片等大载体，默认的 `bufio.Scanner` 缓冲区（64KB）远远不够，必须显式扩容。

## 踩坑总结

| 坑 | 症状 | 解法 |
|----|------|------|
| 并发写 HTTP 响应 | `concurrent write` panic | `sync.Mutex` 保护所有写操作 |
| goroutine 泄漏 | 连接关闭后 goroutine 不退出 | `WaitGroup` + 5秒超时兜底 |
| SSE 大载荷截断 | base64 图片丢失 | 扩大 Scanner 缓冲区到 64MB |
| 长连接静默断开 | 客户端误以为连接已断 | Ping 心跳保活（可配置间隔） |
| 向已关闭 channel 发送 | panic: send on closed channel | `SafeSendBool` 模式 |

## 适用场景

- AI 对话流式代理（ChatGPT / Claude / Gemini 等）
- 实时日志推送
- 任何需要长连接 SSE + 格式转换的代理网关

## 相关页面

