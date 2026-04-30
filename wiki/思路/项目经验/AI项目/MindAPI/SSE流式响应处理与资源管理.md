---
title: SSE流式响应处理与资源管理
category: 项目经验
direction: AI项目
project: MindAPI
tags:
  - SSE
  - 流式处理
  - goroutine管理
  - 超时控制
  - Ping心跳
scenes:
  - AI流式响应中继
  - 大负载SSE解析
  - 连接保活
pitfalls:
  - 大base64负载解析失败
  - goroutine泄漏
  - 客户端断开未清理
capabilities:
  - StreamScanner大负载处理
  - Ping心跳连接保活
complexity: ⭐⭐⭐
created: 2026-04-10
---

# SSE流式响应处理与资源管理

## 问题背景

AI API 的流式响应（SSE）中继面临以下挑战：

1. **大负载解析**：图像生成等场景，base64 数据可能跨越多个 SSE 分块
2. **连接保活**：长时间无数据时，客户端可能超时断开
3. **资源清理**：客户端断开时，需要正确清理 goroutine 和连接
4. **超时控制**：防止无限等待上游响应

## StreamScanner 核心实现

```go
// relay/helper/stream_scanner.go

type StreamScannerConfig struct {
    MaxBufferSize    int           // 最大缓冲区大小（字节）
    PingInterval     time.Duration // Ping 间隔
    StreamingTimeout time.Duration // 流式超时
}

func DefaultConfig() StreamScannerConfig {
    maxBuffer := 4 * 1024 * 1024 // 默认 4MB
    if envMB := os.Getenv("STREAM_SCANNER_MAX_BUFFER_MB"); envMB != "" {
        if mb, err := strconv.Atoi(envMB); err == nil && mb > 0 {
            maxBuffer = mb * 1024 * 1024
        }
    }
    
    timeout := 300 * time.Second
    if envTimeout := os.Getenv("STREAMING_TIMEOUT"); envTimeout != "" {
        if t, err := strconv.Atoi(envTimeout); err == nil && t > 0 {
            timeout = time.Duration(t) * time.Second
        }
    }
    
    return StreamScannerConfig{
        MaxBufferSize:    maxBuffer,
        PingInterval:     30 * time.Second,
        StreamingTimeout: timeout,
    }
}
```

### 主处理函数

```go
func StreamScannerHandler(
    c *gin.Context,
    resp *http.Response,
    dataHandler func(data []byte) ([]byte, error),
    doneHandler func() ([]byte, error),
) error {
    config := DefaultConfig()
    
    // 设置响应头
    c.Header("Content-Type", "text/event-stream")
    c.Header("Cache-Control", "no-cache")
    c.Header("Connection", "keep-alive")
    c.Header("X-Accel-Buffering", "no")
    
    // 创建 scanner
    scanner := bufio.NewScanner(resp.Body)
    scanner.Buffer(make([]byte, 0, 64*1024), config.MaxBufferSize)
    
    // 通道和同步
    dataChan := make(chan []byte, 100)
    errChan := make(chan error, 1)
    doneChan := make(chan struct{})
    
    var wg sync.WaitGroup
    
    // 启动扫描 goroutine
    wg.Add(1)
    go func() {
        defer wg.Done()
        defer close(dataChan)
        scanLoop(scanner, dataChan, errChan, doneChan, config)
    }()
    
    // 启动写入 goroutine
    wg.Add(1)
    go func() {
        defer wg.Done()
        writeLoop(c, dataChan, dataHandler, doneHandler, errChan, doneChan, config)
    }()
    
    // 等待完成或错误
    select {
    case err := <-errChan:
        close(doneChan)
        wg.Wait()
        return err
    case <-c.Request.Context().Done():
        close(doneChan)
        wg.Wait()
        return c.Request.Context().Err()
    }
}
```

### 扫描循环

```go
func scanLoop(
    scanner *bufio.Scanner,
    dataChan chan<- []byte,
    errChan chan<- error,
    doneChan <-chan struct{},
    config StreamScannerConfig,
) {
    timeout := time.NewTimer(config.StreamingTimeout)
    defer timeout.Stop()
    
    for {
        select {
        case <-doneChan:
            return
        default:
        }
        
        // 重置超时
        if !timeout.Stop() {
            select {
            case <-timeout.C:
            default:
            }
        }
        timeout.Reset(config.StreamingTimeout)
        
        // 扫描下一行
        if !scanner.Scan() {
            if err := scanner.Err(); err != nil {
                select {
                case errChan <- err:
                default:
                }
            }
            return
        }
        
        line := scanner.Bytes()
        
        // 复制数据（scanner 会复用缓冲区）
        data := make([]byte, len(line))
        copy(data, line)
        
        select {
        case dataChan <- data:
        case <-doneChan:
            return
        case <-timeout.C:
            select {
            case errChan <- errors.New("streaming timeout"):
            default:
            }
            return
        }
    }
}
```

### 写入循环（含 Ping 心跳）

```go
func writeLoop(
    c *gin.Context,
    dataChan <-chan []byte,
    dataHandler func([]byte) ([]byte, error),
    doneHandler func() ([]byte, error),
    errChan chan<- error,
    doneChan <-chan struct{},
    config StreamScannerConfig,
) {
    pingTicker := time.NewTicker(config.PingInterval)
    defer pingTicker.Stop()
    
    flusher, _ := c.Writer.(http.Flusher)
    
    for {
        select {
        case <-doneChan:
            return
            
        case <-pingTicker.C:
            // 发送 Ping 保活
            _, err := c.Writer.Write([]byte(": ping\n\n"))
            if err != nil {
                select {
                case errChan <- err:
                default:
                }
                return
            }
            if flusher != nil {
                flusher.Flush()
            }
            
        case data, ok := <-dataChan:
            if !ok {
                // 通道关闭，调用完成处理器
                if doneHandler != nil {
                    if finalData, err := doneHandler(); err == nil && len(finalData) > 0 {
                        c.Writer.Write(finalData)
                        if flusher != nil {
                            flusher.Flush()
                        }
                    }
                }
                select {
                case errChan <- nil:
                default:
                }
                return
            }
            
            // 处理数据
            processed, err := dataHandler(data)
            if err != nil {
                select {
                case errChan <- err:
                default:
                }
                return
            }
            
            if len(processed) > 0 {
                _, err = c.Writer.Write(processed)
                if err != nil {
                    select {
                    case errChan <- err:
                    default:
                    }
                    return
                }
                if flusher != nil {
                    flusher.Flush()
                }
            }
        }
    }
}
```

## SSE 数据解析

### 解析 SSE 行

```go
func ParseSSELine(line []byte) (eventType string, data []byte, ok bool) {
    line = bytes.TrimSpace(line)
    
    // 空行或注释
    if len(line) == 0 || line[0] == ':' {
        return "", nil, false
    }
    
    // 解析 event: 行
    if bytes.HasPrefix(line, []byte("event:")) {
        eventType = string(bytes.TrimSpace(line[6:]))
        return eventType, nil, true
    }
    
    // 解析 data: 行
    if bytes.HasPrefix(line, []byte("data:")) {
        data = bytes.TrimSpace(line[5:])
        
        // 检查是否为 [DONE] 标记
        if bytes.Equal(data, []byte("[DONE]")) {
            return "done", nil, true
        }
        
        return "data", data, true
    }
    
    return "", nil, false
}
```

### OpenAI 格式转换

```go
func ConvertStreamChunk(data []byte, info *RelayInfo) ([]byte, error) {
    var chunk dto.ChatCompletionsStreamResponse
    if err := common.Unmarshal(data, &chunk); err != nil {
        return nil, err
    }
    
    // 格式转换逻辑（根据目标格式）
    switch info.RelayFormat {
    case types.RelayFormatOpenAI:
        return data, nil // 已是 OpenAI 格式
        
    case types.RelayFormatClaude:
        return convertToClaudeStreamFormat(&chunk)
        
    case types.RelayFormatGemini:
        return convertToGeminiStreamFormat(&chunk)
    }
    
    return data, nil
}
```

## 资源管理

### 客户端断开检测

```go
func StreamScannerHandler(c *gin.Context, ...) error {
    // 监听客户端断开
    clientGone := c.Request.Context().Done()
    
    go func() {
        <-clientGone
        // 客户端断开，关闭上游连接
        resp.Body.Close()
    }()
    
    // ...
}
```

### WaitGroup 确保清理

```go
func StreamScannerHandler(...) error {
    var wg sync.WaitGroup
    doneChan := make(chan struct{})
    
    // 启动 goroutine 时增加计数
    wg.Add(2)
    go func() {
        defer wg.Done()
        // ...
    }()
    go func() {
        defer wg.Done()
        // ...
    }()
    
    // 完成时关闭 doneChan 并等待所有 goroutine 退出
    defer func() {
        close(doneChan)
        wg.Wait()
    }()
    
    // ...
}
```

### 上游响应关闭

```go
func handleStreamResponse(c *gin.Context, resp *http.Response, ...) {
    // 确保响应体被关闭
    defer resp.Body.Close()
    
    // 处理流式响应
    err := StreamScannerHandler(c, resp, dataHandler, doneHandler)
    if err != nil {
        logger.Error("stream handler error", "error", err)
    }
}
```

## 缓冲区配置

### 环境变量配置

```bash
# 最大缓冲区大小（MB），用于处理大 base64 负载
export STREAM_SCANNER_MAX_BUFFER_MB=16

# 流式响应超时（秒）
export STREAMING_TIMEOUT=600
```

### 动态缓冲区

```go
func NewDynamicScanner(reader io.Reader) *bufio.Scanner {
    scanner := bufio.NewScanner(reader)
    
    // 初始缓冲区 64KB
    initialBuf := make([]byte, 0, 64*1024)
    
    // 最大缓冲区从环境变量读取
    maxSize := getMaxBufferSize()
    
    scanner.Buffer(initialBuf, maxSize)
    
    // 自定义分割函数（按行分割，保留换行符）
    scanner.Split(scanLinesWithNewline)
    
    return scanner
}

func scanLinesWithNewline(data []byte, atEOF bool) (advance int, token []byte, err error) {
    if atEOF && len(data) == 0 {
        return 0, nil, nil
    }
    
    if i := bytes.IndexByte(data, '\n'); i >= 0 {
        return i + 1, data[0 : i+1], nil
    }
    
    if atEOF {
        return len(data), data, nil
    }
    
    // 需要更多数据
    return 0, nil, nil
}
```

## 常见陷阱

### 1. 大 base64 负载解析失败

**问题**：图像生成响应中的 base64 数据超过默认缓冲区大小

**解决**：增加 `STREAM_SCANNER_MAX_BUFFER_MB` 环境变量

### 2. goroutine 泄漏

**问题**：客户端断开后，扫描 goroutine 仍在阻塞读取

**解决**：使用 `doneChan` 信号和 `select` 确保 goroutine 能够退出

```go
select {
case <-doneChan:
    return
case dataChan <- data:
}
```

### 3. Ping 与数据竞争

**问题**：Ping 和数据同时写入导致数据混乱

**解决**：在同一个 goroutine 中处理 Ping 和数据写入

### 4. 缓冲区复用

**问题**：Scanner 复用缓冲区，数据被覆盖

**解决**：发送前复制数据

```go
data := make([]byte, len(line))
copy(data, line)
dataChan <- data
```

## 相关文档

- [[MindAPI-项目全景与核心架构]]
- [[多提供商渠道适配器模式]]
