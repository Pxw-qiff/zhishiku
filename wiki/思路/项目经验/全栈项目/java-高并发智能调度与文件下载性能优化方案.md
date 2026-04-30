---
title: 高并发智能调度与文件下载性能优化方案
category: 项目经验
direction: 全栈项目
project: PDF-10TB
tags:
  - Java
  - 分布式调度
  - 网络通信
  - 线程池
scenes:
  - 需要支撑每天下载 10TB PDF 文件，网络 I/O 等待时间长且经常有超时失败的任务变成无法流转的“僵尸任务”。
  - 大型语料库下载、云盘同步、媒体素材自动化采集的大规模爬虫/离线调度系统。
  - 需要一天跑下来能稳定下载好几个T的内容，如果下载中断、失败、或者程序意外重启，系统得自动接力继续重试，不能让人去盯着看哪里断了。
pitfalls:
  - 连接池被并发消费者占满导致新任务阻塞假死
  - 程序意外终止时遗留的processing僵尸任务阻碍队列流转
  - 小容量 Buffer 在巨型文件下载中激起极高的磁盘 read/write I/O 而打满 CPU
created: 2026-04-11
complexity: ⭐⭐⭐
capabilities:
  - 线程池配置与拒绝策略
---
## 业务背景
要处理大量高强度、高并发的 PDF 文件下载任务并上传到目标对象存储平台（OBS）。任务并发设定为 30，下载服务如果配置不当将引起巨大的系统开销和不稳定性。在早期运行中，存在三个致命问题：1) 网络异常或系统被中止时，正在处理的下载任务在库内永远停留在 `processing` 变成“僵尸”。2) 从 InputStream 导流到 FileOutputStream 使用的是基础 8KB buffer，导致下载大段 PDF 时 CPU 占用飙升。3) MySQL 数据库连接池默认的 80 不足以应对 30下载+12导入+后台常驻处理的总峰值要求，引发拿不到 Connection 的排队宕灾。

## 业务规则与数据设计
- 下载状态机：`pending` -> `processing` -> `completed` / `failed` (可重试)。
- **智能退避重试**：失败不可立刻重试，需要通过指数退避进行 3 次休眠 (2^attempt 秒)，比如 1秒, 4秒, 8秒，来缓解源服务器防火墙侦测。
- **关联逻辑设计**：任务一旦 `completed` 后不仅标志结束，必须立即在同一流程里驱动 `UploadService.createTask`（如果上传服务启用），使它平滑介入 OBS 上传通道。

## 完整实现流程
1. **僵尸任务肃清 (Startup Hook)**：服务通过 `startScheduler` 启动时，第一步触发清理：`UPDATE task SET status='pending' WHERE status='processing'`，瞬间释放所有在上次关闭来不及处理回滚的记录。
2. **防暴跌补偿限流器**：`@Scheduled` 定时任务每 20 秒去数据库根据 Priority 和 进库时间抽取 `batchSize` 任务。将其包装给 `downloadThreadPool.submit`。如果线程池 Queue 满了抛出 `RejectedExecutionException` 决不丢弃，而是在 catch 块中显式将状态改回 `pending`，实现温和减压回放。
3. **下载管线**：随机取用 Cookie -> 拼装 URL 开网络请求流 -> 核验大小 (-1视为失效) -> IO 对接 (使用改造后的极速 64KB ByteBuffer)。
4. **异常探知分类**：遇到报错后进入重试循环，记录各种特殊错误状态码（404/403/500）便于后续分析归档。

## 关键代码实现
```java
// 僵尸任务复活与统一降级异常处理
@Scheduled(fixedDelayString = "${download.scheduler-interval-seconds:20}000")
public void scheduleDownloadTasks() {
    List<PdfDownloadTask> pendingTasks = mapper.selectPendingTasks("pending", batchSize);
    for (PdfDownloadTask task : pendingTasks) {
        try {
            task.setStatus("processing");
            mapper.updateById(task);
            
            // 如果线程池或队列爆满，这里将抛出异常
            downloadThreadPool.submit(() -> downloadFile(task));
            
        } catch (RejectedExecutionException e) {
            // 限流保护：线程池已满，主动把当前拉取的任务放回队列！这是保障高并发健壮性的核心！
            task.setStatus("pending");
            mapper.updateById(task);
        }
    }
}
```

```java
// 下载流管道提速：从 8KB 到 64KB 
try (InputStream is = connection.getInputStream();
     FileOutputStream fos = new FileOutputStream(tmpFilepath)) {
    
    // 【关键优化】早期设为 new byte[8192]，100MB文件需要做 12800次 I/O 写，疯狂吃紧 CPU。 
    // 修改为 65536 后 I/O 次数缩减为千余次，大幅降活耗时。
    byte[] buffer = new byte[65536]; 
    int bytesRead;
    long totalRead = 0;

    while ((bytesRead = is.read(buffer)) != -1) {
        fos.write(buffer, 0, bytesRead);
        totalRead += bytesRead;
        // 动态记录下载进度（可选增加心跳上报限制减轻频率）
    }
    fos.flush();
}
```

## 遇到的问题与解决过程
1. **调度系统全盘冻结不可用**：之前逐条查僵尸任务去 `UPDATE` 恢复 `pending`，一旦宕机遗留了一千条，下次启动服务硬生生卡在 `startScheduler` 长达十秒甚至更久。使用原生 MyBatis 一条自定义长 UPDATE 语句 `UPDATE ... WHERE status='processing'` 把重置压缩到了毫秒级。
2. **下载速度被瓶颈死死钳住且 CPU 高**：经过排查监控不是网速问题，而是写入本地的 NIO 流被极小的 8KB 默认缓冲区频繁触发上下文切换截断，改为 64KB（`new byte[65536]`）有效解决了本地磁盘 I/O 阻塞造成的性能降级。

## 可复用经验
- `RejectedExecutionException` 不要当做一般的运行时报错屏蔽掉，相反它是我们构建“弹性反压（Backpressure）系统”的最好天然屏障！在 catch 它的时候退还任务，实现了一个无需引入 MQ 单机超稳健消费池。
- **所有下载必须使用 `.tmp` 当中间体**，哪怕断电重启都可以只根据后缀判定这文件是个残次品去删掉，如果直接使用终态名字写会导致验证机制瘫痪。流闭环 `finally` 关闭后，再采用 `Files.move(..., REPLACE_EXISTING)` 这个原则无论对于小脚本还是企业级系统都要遵从。

## 适用场景
海量爬虫业务、素材管理服务器、大量文件搬运和转发代理节点。
