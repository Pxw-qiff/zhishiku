---
title: MCP动态工具集成架构
category: AI知识
direction: AI应用开发
tech: CLI代理系统
tags:
  - MCP协议
  - 动态工具发现
  - 多传输层
  - 工具注册
  - 插件化架构
scenes:
  - AI Agent需要动态加载外部工具能力
  - 第三方服务通过标准协议接入Agent系统
  - 插件化工具扩展与多来源配置管理
pitfalls:
  - MCP服务连接超时导致工具不可用
  - 工具命名冲突覆盖内置工具
  - 本地进程型服务并发启动资源争抢
  - 传输层选择不当导致连接失败
created: 2026-04-10
updated: 2026-04-20
complexity: ⭐⭐⭐
project: claude-code
related:
  - type: 互补方案
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-工具集注册与安全门禁
    note: 本文总结 MCP 动态工具发现和命名空间隔离的通用模式，对方补足 Hermes 在统一注册表、toolsets、审批与环境过滤中的落地细节。
---

## 业务背景

AI Agent系统的工具能力通常是内置的（文件读写、Shell执行、代码搜索等），但实际业务中经常需要：

1. **接入外部服务**：数据库查询、API调用、云服务操作等非内置能力
2. **动态扩展**：不同项目需要不同的工具集，无法在编译时确定
3. **多来源管理**：企业级配置、用户个人配置、项目级配置可能定义不同的MCP服务
4. **协议标准化**：第三方工具提供者需要一个统一的接入协议

claude-code通过集成MCP（Model Context Protocol）协议解决这一问题，实现了动态工具发现、多传输层连接、自动命名空间隔离的完整插件化工具架构。

**核心挑战：**
- 如何在不修改Agent核心代码的情况下，动态加载任意数量的外部工具？
- 如何处理多个MCP服务提供同名工具的冲突？
- 如何管理不同传输层（进程/HTTP/WebSocket）的连接生命周期？
- 如何在企业/用户/项目多级配置之间确定优先级？

## 业务规则与数据设计

### 核心数据结构

```typescript
// MCP服务配置（支持多种传输类型）
type McpServerConfig = {
  // 传输类型决定连接方式
  type: 'stdio' | 'sse' | 'http' | 'ws' | 'sdk';
  
  // stdio类型：启动子进程
  command?: string;        // 可执行文件路径
  args?: string[];         // 命令行参数
  env?: Record<string, string>; // 环境变量
  
  // 网络类型：URL连接
  url?: string;            // SSE/HTTP/WS的服务地址
  
  // SDK类型：进程内传输
  // 无需额外配置
};

// 带作用域的配置（标识配置来源）
type ScopedMcpServerConfig = McpServerConfig & {
  scope: 'enterprise' | 'user' | 'project' | 'local' | 'dynamic' | 'claude.ai';
};

// MCP工具的内部标识信息
type McpToolInfo = {
  serverName: string;   // 所属MCP服务名
  toolName: string;     // MCP侧的原始工具名
};

// 工具的完整限定名格式
// mcp__<serverName>__<toolName>
// 例: mcp__database__query_table
```

### 配置优先级规则

```mermaid
graph TD
    A[getAllMcpConfigs] --> B[Enterprise配置]
    B --> C{exclusive模式?}
    C -->|是| D[仅加载Enterprise]
    C -->|否| E[继续加载]
    E --> F[Local配置]
    F --> G[Project配置]
    G --> H[User配置]
    H --> I[Dynamic/Plugin配置]
    I --> J[claude.ai配置]
    J --> K[去重合并]
    K --> L[最终配置列表]
```

**关键规则：**
1. **Enterprise独占模式**：企业配置设置exclusive时，阻止所有其他来源的配置加载
2. **同名覆盖**：`getMcpConfigByName`按enterprise→local→project→user顺序查找，首次命中即返回
3. **策略过滤**：Enterprise可定义策略阻止特定服务或传输类型

## 完整实现流程

### 1. MCP服务发现与配置加载

```typescript
async function getAllMcpConfigs(): Promise<Map<string, ScopedMcpServerConfig>> {
  const configs = new Map<string, ScopedMcpServerConfig>();
  
  // 1. 加载Enterprise配置（最高优先级）
  const enterpriseConfigs = await loadEnterpriseConfigs();
  if (enterpriseConfigs.exclusive) {
    // 独占模式：仅使用Enterprise配置
    return enterpriseConfigs.servers;
  }
  
  // 2. 依次加载各作用域配置
  const localConfigs = await loadLocalConfigs();      // .claude/local/mcp.json
  const projectConfigs = await loadProjectConfigs();   // .claude/mcp.json
  const userConfigs = await loadUserConfigs();          // ~/.claude/mcp.json
  const dynamicConfigs = await loadDynamicPluginConfigs();
  
  // 3. 按优先级合并（先加入的优先）
  for (const [name, config] of enterpriseConfigs.servers) {
    configs.set(name, { ...config, scope: 'enterprise' });
  }
  for (const [name, config] of localConfigs) {
    if (!configs.has(name)) {
      configs.set(name, { ...config, scope: 'local' });
    }
  }
  for (const [name, config] of projectConfigs) {
    if (!configs.has(name)) {
      configs.set(name, { ...config, scope: 'project' });
    }
  }
  for (const [name, config] of userConfigs) {
    if (!configs.has(name)) {
      configs.set(name, { ...config, scope: 'user' });
    }
  }
  
  // 4. 应用策略过滤
  return applyPolicyFilters(configs);
}
```

**配置文件位置：**
- **Enterprise**：管理员下发的集中配置
- **User**：`~/.claude/mcp.json`（全局个人配置）
- **Project**：`<project>/.claude/mcp.json`（项目级配置，可提交到Git）
- **Local**：`<project>/.claude/local/mcp.json`（本地覆盖，不提交Git）
- **Dynamic**：通过插件API注册的运行时配置

### 2. 连接建立与两阶段加载

```typescript
// React Hook管理MCP连接生命周期
function useManageMCPConnections(appState: AppState) {
  useEffect(() => {
    async function connectAll() {
      const configs = await getAllMcpConfigs();
      
      // 阶段1：按传输类型分批连接
      const localServers = filterByType(configs, ['stdio', 'sdk']);
      const remoteServers = filterByType(configs, ['sse', 'http', 'ws']);
      
      // 本地服务：低并发（进程启动开销大）
      await processBatched(
        localServers,
        connectServer,
        getMcpServerConnectionBatchSize()  // 默认较低，如2-3
      );
      
      // 远程服务：高并发（仅网络连接）
      await processBatched(
        remoteServers,
        connectServer,
        getRemoteMcpServerConnectionBatchSize()  // 默认较高，如5-10
      );
      
      // 阶段2：加载claude.ai来源的MCP配置
      const cloudConfigs = await loadClaudeAiConfigs();
      await processBatched(cloudConfigs, connectServer, getRemoteMcpServerConnectionBatchSize());
    }
    
    connectAll();
  }, []);
}
```

**并发限制的设计动机：**
- **stdio类型**需要启动子进程（fork/exec），系统资源开销大，并发过高会导致进程创建失败
- **网络类型**仅需TCP连接，可以更高并发
- 两阶段加载确保核心配置（本地/项目）优先就绪，云端配置延迟加载

### 3. MCPTool动态包装器

```typescript
// 将MCP协议的原始工具转换为Claude Code的Tool接口
async function fetchToolsForClient(
  serverName: string,
  client: McpClient
): Promise<Tool[]> {
  // 1. 从MCP服务获取工具列表
  const mcpTools = await client.listTools();
  
  return mcpTools.map(mcpTool => {
    // 2. 构建完整限定名（防冲突的核心机制）
    const qualifiedName = buildMcpToolName(serverName, mcpTool.name);
    // 结果: "mcp__database__query_table"
    
    // 3. 转换为Claude Code Tool接口
    return {
      name: qualifiedName,
      description: mcpTool.description,
      inputSchema: sanitizeSchema(mcpTool.inputSchema),
      
      // 4. 存储原始信息，用于权限检查和调用路由
      mcpInfo: {
        serverName: serverName,
        toolName: mcpTool.name
      },
      
      // 5. 包装调用方法
      async call(input: any, context: ToolUseContext): Promise<ToolResult> {
        return await callMcpTool(client, mcpTool.name, input, context);
      },
      
      // 6. 权限检查代理
      async checkPermissions(input: any, context: ToolUseContext) {
        return await checkMcpToolPermission(serverName, mcpTool.name, input, context);
      },
      
      // 7. 结果大小限制
      get maxResultSizeChars() {
        return 100 * 1024; // MCP工具默认100KB限制
      }
    };
  });
}

// 命名空间构建函数
function buildMcpToolName(serverName: string, toolName: string): string {
  return `mcp__${serverName}__${toolName}`;
}

// 反解析函数（从限定名提取服务和工具信息）
function mcpInfoFromString(qualifiedName: string): McpToolInfo | null {
  const match = qualifiedName.match(/^mcp__(.+?)__(.+)$/);
  if (!match) return null;
  return { serverName: match[1], toolName: match[2] };
}
```

**SDK模式的特殊处理：**
```typescript
// SDK MCP服务可以跳过命名空间前缀，直接覆盖内置工具
if (serverType === 'sdk' && process.env.CLAUDE_AGENT_SDK_MCP_NO_PREFIX) {
  // 使用原始工具名，允许MCP工具替代内置工具
  // 场景：SDK集成商自定义read_file/write_file等核心工具的行为
  return mcpTool.name;
}
```

### 4. 四种传输层实现

```typescript
// 根据配置类型选择传输层
function getMcpServerType(config: McpServerConfig): TransportType {
  if (config.type) return config.type;
  
  // 未指定时的推断逻辑
  if (config.command) return 'stdio';
  if (config.url?.includes('sse')) return 'sse';
  if (config.url?.startsWith('ws')) return 'ws';
  if (config.url) return 'http';
  
  return 'stdio'; // 默认
}

async function connectServer(
  name: string,
  config: McpServerConfig
): Promise<McpClient> {
  const type = getMcpServerType(config);
  
  switch (type) {
    case 'stdio':
      // 启动子进程，通过stdin/stdout通信
      // 适用：本地CLI工具、Python脚本、Node脚本
      return await connectStdio({
        command: config.command!,
        args: config.args || [],
        env: { ...process.env, ...config.env }
      });
      
    case 'sse':
      // HTTP EventSource长连接
      // 适用：需要服务端推送的远程服务
      return await connectSSE({
        url: config.url!,
        headers: config.headers
      });
      
    case 'http':
      // 标准HTTP请求/响应（Streamable HTTP）
      // 适用：标准REST API风格的MCP服务
      return await connectStreamableHttp({
        url: config.url!,
        headers: config.headers
      });
      
    case 'ws':
      // WebSocket双向通信
      // 适用：需要高频双向通信的场景
      return await connectWebSocket({
        url: config.url!,
        protocols: config.protocols
      });
      
    case 'sdk':
      // 进程内直接调用（零网络开销）
      // 适用：SDK集成，工具实现在同一进程中
      return await connectInProcess(config.sdkTransport);
  }
}
```

### 5. /mcp 管理命令

```typescript
// /mcp slash命令的子命令路由
const mcpSubCommands = {
  // 列出所有已配置的MCP服务及其状态
  'list': async function mcpListHandler(context: CommandContext) {
    const configs = await getAllMcpConfigs();
    
    for (const [name, config] of configs) {
      // 对每个服务执行健康检查
      const client = context.appState.mcpClients.get(name);
      const status = client 
        ? await checkClientHealth(client)
        : 'disconnected';
      
      console.log(`${name} [${config.scope}] ${config.type} → ${status}`);
    }
  },
  
  // 添加新的MCP服务配置
  'add': async function mcpAddHandler(name: string, config: McpServerConfig) {
    // 验证配置格式（使用McpServerConfigSchema）
    const validated = McpServerConfigSchema.parse(config);
    
    // 写入到当前作用域的配置文件
    await saveMcpConfig(name, validated, 'project');
    
    // 立即尝试连接
    await connectServer(name, validated);
  },
  
  // 从Claude Desktop导入配置
  'add-from-claude-desktop': async function() {
    // 读取Claude Desktop的MCP配置文件
    const desktopConfig = await readClaudeDesktopMcpConfig();
    // 转换格式并导入
    for (const [name, config] of Object.entries(desktopConfig)) {
      await saveMcpConfig(name, config, 'user');
    }
  },
  
  // 移除MCP服务
  'remove': async function(name: string) {
    await disconnectServer(name);
    await removeMcpConfig(name);
  },
  
  // 查看单个服务详情
  'get': async function(name: string) {
    const config = await getMcpConfigByName(name);
    const tools = await fetchToolsForClient(name, getClient(name));
    console.log(`配置: ${JSON.stringify(config)}`);
    console.log(`工具数: ${tools.length}`);
    tools.forEach(t => console.log(`  - ${t.name}: ${t.description}`));
  },
  
  // JSON格式批量添加
  'add-json': async function(jsonConfig: string) {
    const parsed = McpJsonConfigSchema.parse(JSON.parse(jsonConfig));
    for (const [name, config] of Object.entries(parsed)) {
      await saveMcpConfig(name, config, 'project');
    }
  }
};
```

### 6. 连接重连与错误恢复

```typescript
async function reconnectMcpServerImpl(
  serverName: string,
  appState: AppState
): Promise<ReconnectResult> {
  try {
    // 1. 断开旧连接
    const existingClient = appState.mcpClients.get(serverName);
    if (existingClient) {
      await existingClient.close();
    }
    
    // 2. 清除凭据缓存（强制重新认证）
    invalidateKeychainCache(serverName);
    
    // 3. 重新获取配置（可能已更新）
    const config = await getMcpConfigByName(serverName);
    if (!config) {
      return { success: false, error: '配置不存在' };
    }
    
    // 4. 建立新连接
    const client = await connectServer(serverName, config);
    appState.mcpClients.set(serverName, client);
    
    // 5. 重新加载工具、命令、资源
    const tools = await fetchToolsForClient(serverName, client);
    const resources = await fetchResourcesForClient(serverName, client);
    const skills = await fetchMcpSkillsForClient(serverName, client);
    
    // 6. 更新AppState中的工具注册表
    updateToolRegistry(appState, serverName, tools);
    
    return { success: true, toolCount: tools.length };
    
  } catch (error) {
    logger.error(`MCP重连失败: ${serverName}`, error);
    return { success: false, error: error.message };
  }
}
```

### 7. Resource和Prompt处理

```typescript
// 获取MCP服务提供的静态资源
async function fetchResourcesForClient(
  serverName: string,
  client: McpClient
): Promise<void> {
  // 1. 检查服务是否支持资源能力
  if (!client.capabilities?.resources) return;
  
  // 2. 获取资源列表
  const resources = await client.listResources();
  
  // 3. 如果有资源且尚未注册资源工具，自动添加
  if (resources.length > 0 && !hasResourceTools(serverName)) {
    // 注入两个隐式工具：列出资源 + 读取资源
    registerTool(new ListMcpResourcesTool(serverName, client));
    registerTool(new ReadMcpResourceTool(serverName, client));
  }
}

// MCP工具调用结果的内容转换
function transformResultContent(mcpResult: McpCallResult): ToolResult {
  // MCP协议返回的内容可能包含多种类型
  return mcpResult.content.map(block => {
    switch (block.type) {
      case 'text':
        return { type: 'text', text: block.text };
      case 'image':
        return { type: 'image', source: { type: 'base64', data: block.data } };
      case 'resource':
        return { type: 'text', text: `[Resource: ${block.uri}]\n${block.text}` };
      default:
        return { type: 'text', text: JSON.stringify(block) };
    }
  });
}
```

### 8. 工具调用超时保护

```typescript
async function callMcpTool(
  client: McpClient,
  toolName: string,
  input: any,
  context: ToolUseContext
): Promise<ToolResult> {
  const TOOL_CALL_TIMEOUT = 120_000; // 2分钟超时
  const PROGRESS_LOG_INTERVAL = 15_000; // 15秒打印一次进度
  
  // 1. 设置进度日志（长时间运行的工具给用户反馈）
  const progressTimer = setInterval(() => {
    logger.info(`MCP工具 ${toolName} 仍在执行中...`);
  }, PROGRESS_LOG_INTERVAL);
  
  try {
    // 2. 使用Promise.race实现超时控制
    const result = await Promise.race([
      client.callTool(toolName, input),
      new Promise((_, reject) => 
        setTimeout(() => reject(new Error(`MCP工具调用超时: ${toolName} (${TOOL_CALL_TIMEOUT}ms)`)), 
        TOOL_CALL_TIMEOUT)
      )
    ]);
    
    // 3. 转换MCP响应为Claude Code格式
    return transformResultContent(result);
    
  } catch (error) {
    return {
      content: `MCP工具执行失败: ${error.message}`,
      is_error: true
    };
  } finally {
    clearInterval(progressTimer);
  }
}
```

## 遇到的问题与解决过程

### 问题1：本地MCP服务并发启动导致资源耗尽

**现象**：配置了5个stdio类型的MCP服务，启动时同时fork 5个进程，在资源有限的开发机上偶发进程创建失败。

**根因分析**：
- stdio类型需要fork子进程，每个进程占用独立内存
- 部分MCP服务（如Python环境）启动时需要加载大量依赖
- 并发启动导致瞬时内存和CPU峰值过高

**解决方案**：分批连接 + 本地/远程分离限流
```typescript
// 本地服务低并发批量连接
await processBatched(localServers, connectServer, 2);  // 最多同时启动2个
// 远程服务高并发连接
await processBatched(remoteServers, connectServer, 8); // 最多同时连接8个
```

### 问题2：多来源配置同名冲突

**现象**：用户在全局配置和项目配置中都定义了名为"database"的MCP服务，但指向不同的数据库。

**根因**：
- 缺乏作用域感知的冲突检测
- 加载顺序不确定导致连接目标不稳定

**解决方案**：严格优先级 + scope标记
```typescript
// getMcpConfigByName 按固定优先级查找
// enterprise → local → project → user
// 且用scope字段标记来源，用户可通过 /mcp list 查看每个服务的配置来源
```

### 问题3：工具名与内置工具冲突

**现象**：某个MCP服务提供了名为"read_file"的工具，与Claude Code内置工具同名，导致行为混乱。

**解决方案**：`mcp__` 命名空间前缀强制隔离
```typescript
// MCP工具始终带前缀：mcp__myserver__read_file
// 内置工具保持原名：read_file
// Agent在工具描述中看到完整名称，自然区分

// 唯一例外：SDK模式 + CLAUDE_AGENT_SDK_MCP_NO_PREFIX环境变量
// 允许SDK集成商有意替换内置工具行为
```

## 可复用经验

### 1. 命名空间前缀防冲突模式

**适用场景**：任何支持动态加载插件/工具的系统
```typescript
// 规范：<协议>__<来源>__<名称>
// 优势：
//   - 保证全局唯一
//   - 可反解析出来源信息
//   - 正则匹配方便做批量权限控制
const pattern = /^mcp__(.+?)__(.+)$/;
```

### 2. 分批连接 + 传输层分类限流

**核心思想**：不同传输层的资源开销差异巨大，应分别限流
```typescript
// 进程型（fork开销大）：低并发
await processBatched(stdioServers, connect, LOW_CONCURRENCY);
// 网络型（仅TCP连接）：高并发
await processBatched(httpServers, connect, HIGH_CONCURRENCY);
```

### 3. 多级配置优先级合并

**架构模板**：
```text
Enterprise(管理员强制) > Local(本机覆盖) > Project(团队共享) > User(个人默认)
```
- **Enterprise exclusive**模式：一票否决，仅加载企业配置
- **同名覆盖**：高优先级配置覆盖低优先级
- **scope标记**：每条配置携带来源标识，便于调试和审计

### 4. 隐式工具注入

**设计原则**：当MCP服务声明了某种能力（如resources），自动注入对应的操作工具
```typescript
// 服务声明支持resources → 自动注入 ListResources + ReadResource 两个工具
// 用户无需手动配置，Agent自动获得资源访问能力
if (client.capabilities?.resources) {
  registerTool(new ListMcpResourcesTool(...));
  registerTool(new ReadMcpResourceTool(...));
}
```

## 适用场景

### 直接适用场景
- **AI Agent工具扩展**：任何需要动态加载外部工具的Agent系统
- **IDE插件系统**：VS Code扩展、JetBrains插件的外部服务集成
- **自动化平台**：RPA工具的第三方服务接入
- **API网关**：动态发现和代理后端服务

### 需要适配的场景
- **移动端**：stdio传输不可用，需仅使用网络传输层
- **Serverless**：进程生命周期受限，需特殊处理连接保持
- **高安全环境**：需增加传输层加密和工具调用审计
