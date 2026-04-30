---
name: 多厂商API编排分离
description: 接入多个第三方API的通用架构：Spring自动发现 + 编排层分离 + 执行器只管单次调用
type: reference
---

# 多厂商 API 编排分离

## 通用问题

系统接入了多个第三方 API（LLM、图片、视频等），每个厂商的调用方式、并发限制、认证方式不同。随着接入数量增加：
- 工厂类构造器越来越膨胀（8+ 参数，需要 `@Lazy` 解循环依赖）
- 新增一个厂商要改工厂构造器、改注册代码、改 switch 分支
- 批量并发逻辑和单次调用逻辑混杂在同一个类中

## 解决方案

### 三层架构

```
业务层（Service）
  构建业务上下文 → 调用编排器
         ↓
编排层（BatchOrchestrator）
  Semaphore + 线程池 + 间隔控制 + 重试 + 回调
  从执行器读取并发参数 → 逐个调用执行器
         ↓
执行层（IXxxGenerator / IXxxProvider）
  纯单次 API 调用：generate() / submit() / queryStatus()
  声明：getProviderName() + getConcurrencyProfile()
```

### 核心规则

1. **执行器只管单次调用**——不写任何批量/线程池/回调/重试逻辑
2. **并发参数由执行器声明**——`getMaxConcurrency()` `getMinInterval()` 返回自身能力，编排器读取执行
3. **Spring 自动发现**——所有执行器标注 `@Component`，注入 `List<IXxxGenerator>`，工厂自动收集，新增厂商**零改动工厂构造器**

### 上下文与配置分层

| 层 | 职责 | 不应该做的事 |
|----|------|------------|
| 业务上下文 | 业务数据（项目ID、分镜ID、用户输入） | 不含 baseUrl、apiKey、timeout |
| 运行配置 | 连接参数、超时、重试 | 统一从设置模块读取，不在执行器内部拆解配置 DTO |

## 适用信号

- 工厂构造器超过 3 个参数
- 批量逻辑和单次调用逻辑在同一个类中
- 每次新增厂商都要改多个文件
- 并发参数散落在各处（有的硬编码、有的读配置、有的读深层嵌套 DTO）

## 常见错误

```java
// 反例：工厂构造器集中管理所有依赖
public Factory(ServiceA a, ServiceB b, ServiceC c, ServiceD d,
               @Lazy ServiceE e, ServiceF f, ServiceG g, ServiceH h) {
    register(new Provider1(a));
    register(new Provider2(b, c));
    register(new Provider3(d, e, f, g, h)); // 每加一个要改这里
}
```

正确做法：每个 Provider 独立声明自己的依赖（`@Autowired` 构造器），工厂只负责收集 `List<IProvider>`。
