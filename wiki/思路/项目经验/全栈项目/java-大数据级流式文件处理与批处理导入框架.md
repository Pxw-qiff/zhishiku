---
title: 大数据级流式文件处理与批处理导入框架
category: 项目经验
direction: 全栈项目
project: PDF-10TB
tags:
  - Java
  - 并发编程
  - 性能优化
  - MyBatis-Plus
  - 流式处理
related:
  - 预取缓冲区模型：任务处理器性能优化实战
scenes:
  - 从外部平台获取到数百万条原始JSON/CSV格式的资产列表后，需要导入系统数据库转化为业务任务。
  - 需要防重排重的大文件解析导入场景，如爬虫数据沉淀、多平台商品信息批量挂载、海量用户日志分析。
  - 每天都有几十上百兆的单文件数据，需要上传后快速进库、去重且不卡崩溃服务器。
pitfalls:
  - 内存溢出风险 (OutOfMemoryError)
  - IN子句超出1000参数限制导致SQL报错
  - 频繁创建销毁线程池性能消耗
created: 2026-04-11
complexity: ⭐⭐⭐
capabilities:
  - 性能瓶颈分析与优化
  - MyBatis-Plus批量操作与分页
  - 流式数据处理与批量导入
---
## 业务背景
本项目需要处理大量 PDF 下载任务的数据导入，数据来源是 500MB+ 的文本文件，单文件约包含 200万 条 JSON 格式的元数据（包括下载 URL、文档类别、来源等）。在最开始的实现中，直接通过 `BufferedReader.readLine` 将全量数据读取到 `List<TaskDataDTO>` 中，然后存入内存在循环中去重并插入数据库。这种方式导致在导入期间，Java 进程内存激增 2~4GB，引发频繁的 Full GC（每 10-30秒一次，单次卡顿 1-5秒），极易发生 OOM 崩溃。

## 业务规则与数据设计
- **约束规则**：
  1. 必须根据 `dataCid` 或 `file_md5` 去重，防止重复导入相同的 PDF 下载任务。
  2. Academia.edu 的原始 URL 必须进行格式转换才能真正下载（正则匹配修改路径）。
  3. 能够显示实时导入进度、解析数、新增数、重复跳过数。
- **数据结构**：内存中不再长期维护 `TaskDataDTO` 对象链表，而是采用流控批次缓存，每次凑满 10,000 条进行内部循环处理去重。落库模型为 `PdfDownloadTask`。

## 完整实现流程
当用户上传文件时，系统创建主控进度记录并异步提交给单例线程池。流式读取过程如下：
1. **流式截取**：通过 `BufferedReader` 按行读取，实时 ObjectMapper 转化为 `TaskDataDTO`。
2. **容量判断**：当局部 `List` 容量达到 10,000 时，触发单批次处理函数。
3. **批次内去重**：维护本批次的局部 `LinkedHashMap` 根据 `dataCid` 进行映射去重。
4. **URL 转换映射**：通过 `stream().map()` 将有效地址抽取出来。
5. **拆分数据库 IN 查询**：为防止 MySQL `IN` 参数超长报错（1000限制），将本批次的 10,000 个 URL 再次切割为每次 1,000 个，先后查询数据库存在的名单。
6. **筛选新数据并批量并发插入**：得到必须入库的新任务后，按每批 100 条分割，提交给专用的 12 个独立线程池 `importThreadPool` 执行 MyBatis-Plus `saveBatch`。所有子线程使用 `CountDownLatch` 聚合结果。
7. **清空游标**：完成 10,000 条后调用 `list.clear()`，等待 GC 对短生命周期对象回收。

## 关键代码实现
```java
// 流式解析核心循环
public void executeImportTask(String importTaskId, MultipartFile file) {
    long startTime = System.currentTimeMillis();
    final int STREAM_BATCH_SIZE = 10000;
    
    try (BufferedReader reader = new BufferedReader(
            new InputStreamReader(file.getInputStream(), StandardCharsets.UTF_8))) {
        
        List<TaskDataDTO> streamBatch = new ArrayList<>(STREAM_BATCH_SIZE);
        String line;
        
        while ((line = reader.readLine()) != null) {
            if (line.trim().isEmpty()) continue;
            TaskDataDTO taskData = objectMapper.readValue(line, TaskDataDTO.class);
            streamBatch.add(taskData);
            
            // 达到批次大小，立即处理并清空避免累积OOM
            if (streamBatch.size() >= STREAM_BATCH_SIZE) {
                processBatch(streamBatch);
                streamBatch.clear(); 
            }
        }
        // 处理最后尾部数据
        if (!streamBatch.isEmpty()) {
            processBatch(streamBatch);
        }
    }
}
```

```java
// 解决 MySQL 1000 参数限制与分批落库
private void processBatch(List<TaskDataDTO> batch) {
    // 省略内部基于 HashMap 去重逻辑...
    
    // 找出不存在于 DB 的 URL 名单 (突破 1000 IN 子句限制)
    Set<String> existingUrls = new HashSet<>();
    int dbQueryBatchSize = 1000;
    for (int i = 0; i < allUrls.size(); i += dbQueryBatchSize) {
        int end = Math.min(i + dbQueryBatchSize, allUrls.size());
        List<String> urlBatch = allUrls.subList(i, end);
        existingUrls.addAll(taskMapper.selectExistingUrls(urlBatch));
    }

    // 过滤出真正需要入库的任务
    List<PdfDownloadTask> newTaskList = taskList.stream()
            .filter(task -> !existingUrls.contains(task.getDownloadUrl()))
            .collect(Collectors.toList());

    // 使用复用的线程池执行并发插入 (如 12 线程)
    int saveBatchSize = 100;
    CountDownLatch latch = new CountDownLatch((int) Math.ceil((double) newTaskList.size() / saveBatchSize));
    
    for (int i = 0; i < newTaskList.size(); i += saveBatchSize) {
        int end = Math.min(i + saveBatchSize, newTaskList.size());
        List<PdfDownloadTask> subList = newTaskList.subList(i, end);
        
        importThreadPool.submit(() -> {
            try {
                saveBatch(subList, saveBatchSize); // MyBatisPlus
            } finally {
                latch.countDown();
            }
        });
    }
    latch.await();
}
```

## 遇到的问题与解决过程
1. **老代码用 `newFixedThreadPool` 代价高昂**：每次开启导入时通过 `Executors.newFixedThreadPool(threadCount)` 初始化，结束后 `shutdown`。这消耗了 150ms 左右，但每天如果频繁执行多次会导致应用停顿。通过配置 `@Qualifier` 注入常驻的 Spring Bean 线程池解决。
2. **MyBatis IN 子句报错**：测试时 60 万个任务试图一起送去 `SELECT download_url FROM xxx WHERE url IN (...)`，由于 MySQL 对单次 IN 参数量有限制（一般 <1000）导致抛错停止。引入 `i += 1000` 切割循环分发排查逻辑彻底解决。

## 可复用经验
- 对于大文件的本地处理，**坚决不能将全量数据载入内存维护字典**，改用**局部缓存 + 分段提交**的流式写法，对短生命周期对象让 GC 及时去收集。这种思想可跨越语言用在所有数据清洗节点中。
- 大规模并发 `saveBatch` 的主控线程要记得挂起使用 `CountDownLatch` 或 `CompletableFuture.allOf()`，控制吞吐，否则主线程将瞬间将任务全打给 DB 连接池导致拿不到空闲连接进而超时瘫痪。

## 适用场景
海量日志落库、清洗归档系统、商品SKU主数据导入、文件映射重构。
