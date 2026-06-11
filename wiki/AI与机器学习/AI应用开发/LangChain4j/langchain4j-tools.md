# LangChain4j 工具调用详解

**摘要**：通过 @Tool 和 @P 注解将 Java 方法暴露给 LLM，使 AI 能够调用外部系统、查询数据库、执行计算等操作。
**标签**：#LangChain4j #Tool #FunctionCalling #工具调用 #Agent
**创建日期**：2026-05-08
**最后更新**：2026-05-08
**来源**：https://docs.langchain4j.dev

---

## 概念

工具调用（Function Calling / Tool Use）让 LLM 不再只是生成文本，而是能够：

1. **识别意图**：判断用户请求需要调用哪个工具
2. **提取参数**：从自然语言中解析出工具所需的参数
3. **执行调用**：框架调用对应的 Java 方法
4. **整合结果**：LLM 根据工具返回值生成最终回复

```
用户："北京今天天气怎么样？"
  → LLM 决定调用 getWeather(city="北京")
  → Java 方法执行，返回 "晴，25°C"
  → LLM 回复："北京今天天气晴朗，气温25°C，适合出行。"
```

## 基本用法

### 定义工具类

```java
public class CalculatorTool {

    @Tool("计算两个数的加法")
    public double add(@P("第一个数") double a, @P("第二个数") double b) {
        return a + b;
    }

    @Tool("计算两个数的乘法")
    public double multiply(@P("第一个数") double a, @P("第二个数") double b) {
        return a * b;
    }
}
```

### 注册到 AI Service

```java
Assistant assistant = AiServices.builder(Assistant.class)
        .chatLanguageModel(model)
        .tools(new CalculatorTool())
        .build();

assistant.chat("3.14乘以2等于多少？");
// LLM 自动调用 multiply(3.14, 2.0)，返回 6.28
```

## @Tool 注解

```java
@Tool("工具的描述，告诉 LLM 这个工具做什么、什么时候使用")
public ReturnType methodName(parameters...) { }
```

**描述很重要**——LLM 根据描述决定是否调用此工具。描述应当：
- 说明工具的功能
- 说明什么场景下应该使用
- 如果有限制条件也要说明

```java
@Tool("查询用户的订单列表。当用户询问订单状态、物流信息、购买记录时使用。仅支持查询最近30天的订单。")
public List<Order> queryOrders(@P("用户ID") String userId) {
    return orderService.getRecentOrders(userId);
}
```

## @P 注解 — 参数描述

```java
@Tool("搜索商品")
public List<Product> searchProducts(
    @P("搜索关键词") String keyword,
    @P("最低价格，单位元") Double minPrice,
    @P("最高价格，单位元") Double maxPrice,
    @P("排序方式：price_asc, price_desc, sales") String sortBy
) {
    return productService.search(keyword, minPrice, maxPrice, sortBy);
}
```

LLM 会根据参数描述从用户的自然语言中提取对应的值。

## 支持的参数类型

| 类型 | 示例 |
|------|------|
| 基本类型 | `int`, `double`, `boolean` |
| 包装类型 | `Integer`, `Double`, `Boolean` |
| 字符串 | `String` |
| 枚举 | `enum Priority { HIGH, MEDIUM, LOW }` |
| 列表 | `List<String>` |
| POJO | 自定义对象（会被序列化为 JSON Schema） |

### 枚举参数（推荐）

```java
enum Department { ENGINEERING, MARKETING, SALES, HR }

@Tool("查询部门员工")
public List<Employee> getEmployees(@P("部门") Department dept) {
    return employeeService.findByDepartment(dept);
}
```

枚举类型比字符串更安全——LLM 会从固定选项中选择。

## 实战示例

### 数据库查询工具

```java
@Component
public class DatabaseTool {

    @Autowired
    private JdbcTemplate jdbc;

    @Tool("根据条件查询用户信息")
    public String queryUser(@P("用户名或手机号") String keyword) {
        List<Map<String, Object>> results = jdbc.queryForList(
            "SELECT name, phone, email FROM users WHERE name = ? OR phone = ?",
            keyword, keyword
        );
        return results.isEmpty() ? "未找到用户" : results.toString();
    }
}
```

### HTTP API 调用工具

```java
@Component
public class WeatherTool {

    @Autowired
    private RestTemplate restTemplate;

    @Tool("查询指定城市的天气信息")
    public String getWeather(@P("城市名称，如'北京'") String city) {
        String url = "https://api.weather.com/v1/current?city=" + city;
        WeatherResponse resp = restTemplate.getForObject(url, WeatherResponse.class);
        return String.format("%s：%s，气温%d°C", city, resp.getCondition(), resp.getTemp());
    }
}
```

### 文件操作工具

```java
public class FileTool {

    @Tool("读取指定路径的文本文件内容")
    public String readFile(@P("文件路径") String path) {
        return Files.readString(Path.of(path));
    }

    @Tool("将内容写入指定路径的文件")
    public String writeFile(@P("文件路径") String path, @P("文件内容") String content) {
        Files.writeString(Path.of(path), content);
        return "文件已保存：" + path;
    }
}
```

### 多工具组合

```java
Assistant assistant = AiServices.builder(Assistant.class)
        .chatLanguageModel(model)
        .tools(
            new CalculatorTool(),
            new WeatherTool(),
            new DatabaseTool(),
            new FileTool()
        )
        .build();

// LLM 会自动选择合适的工具
assistant.chat("帮我查一下张三的信息");         // → DatabaseTool
assistant.chat("今天上海天气如何？");            // → WeatherTool
assistant.chat("125 * 37 等于多少？");          // → CalculatorTool
```

## 工具执行流程

```
1. 用户发送消息
2. LLM 分析消息，决定是否需要工具
   ├── 不需要 → 直接生成回复
   └── 需要 → 生成工具调用请求（工具名 + 参数 JSON）
3. LangChain4j 框架解析请求，调用对应 Java 方法
4. 方法返回结果
5. 结果发送回 LLM
6. LLM 可能：
   ├── 根据结果生成最终回复
   └── 继续调用其他工具（链式调用）
7. 最终回复返回给用户
```

## Spring Boot 中的工具注入

在 Spring Boot 中，工具类可以是 Spring Bean，自动注入依赖：

```java
@Component
public class OrderTool {

    @Autowired
    private OrderRepository orderRepo;

    @Autowired
    private LogisticsClient logisticsClient;

    @Tool("查询订单物流信息")
    public String trackOrder(@P("订单号") String orderId) {
        Order order = orderRepo.findById(orderId).orElseThrow();
        LogisticsInfo info = logisticsClient.track(order.getTrackingNumber());
        return info.toString();
    }
}
```

配置中注册：

```java
@Bean
Assistant assistant(ChatLanguageModel model, OrderTool orderTool) {
    return AiServices.builder(Assistant.class)
            .chatLanguageModel(model)
            .tools(orderTool)
            .build();
}
```

## 最佳实践

1. **描述要精确**：@Tool 和 @P 的描述直接影响 LLM 的调用准确率
2. **返回字符串**：工具方法建议返回 String，LLM 更容易理解
3. **错误处理**：工具内部捕获异常，返回有意义的错误消息而非抛出异常
4. **参数用枚举**：有限选项用枚举类型，避免 LLM 传入非法值
5. **单一职责**：每个工具方法只做一件事，不要一个方法做太多
6. **安全考虑**：工具能力意味着 LLM 可以执行真实操作，注意权限控制

## 相关页面

- [[langchain4j-ai-services]] — AI Services 核心机制
- [[langchain4j-agents]] — 多 Agent 编排
- [[langchain4j-overview]] — 框架概述
- [[tool-interface-权限管理设计]] — Agent 工具权限管理通用设计模式
