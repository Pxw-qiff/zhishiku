---
title: Ink React终端渲染系统
category: 编程
direction: 前端
tech: 终端UI
tags:
  - React
  - 终端UI
  - CLI界面
  - 组件化设计
created: 2026-04-09
complexity: ⭐⭐⭐
project: claude-code
---

## 业务背景

传统CLI工具通常使用简单的文本输出，用户体验较差：

1. **信息展示单一**：只能显示纯文本，难以突出重要信息
2. **交互能力有限**：无法实现复杂的用户交互，如进度条、选择器等
3. **布局控制困难**：难以实现复杂的布局和对齐
4. **状态管理混乱**：终端状态和应用状态混合，难以维护

现代CLI工具需要更丰富的界面表现：
- **实时状态显示**：进度条、加载动画、状态指示器
- **结构化信息展示**：表格、列表、树形结构
- **交互式组件**：确认对话框、选择器、输入框
- **响应式布局**：适配不同终端宽度和高度

claude-code项目通过Ink库实现了基于React的终端渲染系统，将Web前端的组件化思维引入终端应用开发，实现了丰富的CLI用户界面。

## 业务规则与数据设计

### 核心架构模型

```typescript
// Ink组件基础类型
interface InkComponent {
  render(): ReactElement;
  props: any;
  state?: any;
}

// 终端渲染上下文
interface TerminalContext {
  stdout: NodeJS.WriteStream;
  stdin: NodeJS.ReadStream;
  dimensions: {
    width: number;
    height: number;
  };
  isTTY: boolean;
  colorSupport: ColorSupport;
}

// 应用状态管理
interface AppState {
  currentView: ViewType;
  isLoading: boolean;
  messages: Message[];
  permissions: PermissionRequest[];
  progress: ProgressInfo[];
  error?: Error;
}

// 布局系统
interface LayoutProps {
  flexDirection?: 'row' | 'column';
  justifyContent?: 'flex-start' | 'center' | 'flex-end' | 'space-between';
  alignItems?: 'flex-start' | 'center' | 'flex-end' | 'stretch';
  padding?: number | [number, number, number, number];
  margin?: number | [number, number, number, number];
  borderStyle?: BorderStyle;
  borderColor?: string;
}
```

### React-to-Terminal渲染流程

```mermaid
graph TD
    A[React组件树] --> B[Ink Reconciler]
    B --> C[Virtual Terminal Nodes]
    C --> D[Layout Engine]
    D --> E[Text Renderer]
    E --> F[ANSI Escape Sequences]
    F --> G[Terminal输出]
    
    H[用户输入] --> I[Event Handler]
    I --> J[State Update]
    J --> K[Component Re-render]
    K --> A
    
    L[Terminal Resize] --> M[Dimension Update]
    M --> N[Layout Recalculation]
    N --> D
```

## 完整实现流程

### 1. 主应用组件结构

```typescript
// 主应用入口
const App: React.FC<AppProps> = ({ appState, onUserInput }) => {
  const [currentView, setCurrentView] = useState<ViewType>('main');
  
  return (
    <Box flexDirection="column" padding={1}>
      {/* 头部状态栏 */}
      <StatusBar 
        status={appState.status}
        environment={appState.environment}
        notifications={appState.notifications}
      />
      
      {/* 主内容区域 */}
      <Box flexGrow={1}>
        {renderCurrentView(currentView, appState)}
      </Box>
      
      {/* 底部输入区域 */}
      <InputArea
        onSubmit={onUserInput}
        isLoading={appState.isLoading}
        placeholder="请输入命令或问题..."
      />
      
      {/* 覆盖层组件 */}
      {appState.pendingPermissions.length > 0 && (
        <PermissionOverlay
          requests={appState.pendingPermissions}
          onResponse={handlePermissionResponse}
        />
      )}
    </Box>
  );
};

function renderCurrentView(view: ViewType, appState: AppState): ReactElement {
  switch (view) {
    case 'conversation':
      return <ConversationView messages={appState.messages} />;
    case 'file_browser':
      return <FileBrowserView currentPath={appState.cwd} />;
    case 'task_monitor':
      return <TaskMonitorView tasks={appState.activeTasks} />;
    case 'settings':
      return <SettingsView settings={appState.settings} />;
    default:
      return <MainMenuView onNavigate={setView} />;
  }
}
```

### 2. 对话消息渲染组件

```typescript
const ConversationView: React.FC<ConversationViewProps> = ({ messages }) => {
  const [visibleMessages, setVisibleMessages] = useState<Message[]>([]);
  const [autoScroll, setAutoScroll] = useState(true);
  
  // 处理消息流式更新
  useEffect(() => {
    if (autoScroll) {
      const lastMessage = messages[messages.length - 1];
      if (lastMessage && lastMessage.type === 'stream') {
        // 流式消息实时更新
        setVisibleMessages(prev => [...prev.slice(0, -1), lastMessage]);
      } else {
        setVisibleMessages(messages);
      }
    }
  }, [messages, autoScroll]);
  
  return (
    <Box flexDirection="column" height="100%">
      <ScrollableArea
        height="100%"
        autoScroll={autoScroll}
        onScrollChange={setAutoScroll}
      >
        {visibleMessages.map((message, index) => (
          <MessageBubble
            key={`${message.id}-${index}`}
            message={message}
            isLast={index === visibleMessages.length - 1}
          />
        ))}
      </ScrollableArea>
    </Box>
  );
};

const MessageBubble: React.FC<MessageBubbleProps> = ({ message, isLast }) => {
  const getMessageStyle = (type: MessageType) => {
    switch (type) {
      case 'user':
        return { color: 'cyan', alignSelf: 'flex-end' };
      case 'assistant':
        return { color: 'green' };
      case 'system':
        return { color: 'yellow', fontStyle: 'italic' };
      case 'error':
        return { color: 'red', backgroundColor: 'redBright' };
      default:
        return { color: 'white' };
    }
  };
  
  return (
    <Box
      flexDirection="column"
      marginBottom={isLast ? 0 : 1}
      borderStyle="round"
      borderColor={getMessageStyle(message.type).color}
      padding={1}
    >
      {/* 消息头部信息 */}
      <Box justifyContent="space-between">
        <Text color="gray">
          {message.type === 'user' ? '您' : 'Claude'}
        </Text>
        <Text color="gray" dimColor>
          {formatTimestamp(message.timestamp)}
        </Text>
      </Box>
      
      {/* 消息内容 */}
      <Box marginTop={1}>
        {message.type === 'assistant' && message.thinking ? (
          <ThinkingIndicator content={message.thinking} />
        ) : (
          <MarkdownRenderer content={message.content} />
        )}
      </Box>
      
      {/* 消息附件 */}
      {message.attachments && message.attachments.length > 0 && (
        <Box marginTop={1}>
          {message.attachments.map((attachment, index) => (
            <AttachmentRenderer
              key={index}
              attachment={attachment}
            />
          ))}
        </Box>
      )}
    </Box>
  );
};
```

### 3. 权限请求对话框组件

```typescript
const PermissionOverlay: React.FC<PermissionOverlayProps> = ({ 
  requests, 
  onResponse 
}) => {
  const [currentRequestIndex, setCurrentRequestIndex] = useState(0);
  const currentRequest = requests[currentRequestIndex];
  
  const handleResponse = useCallback((response: PermissionResponse) => {
    onResponse(currentRequest.id, response);
    
    // 移动到下一个请求
    if (currentRequestIndex < requests.length - 1) {
      setCurrentRequestIndex(prev => prev + 1);
    }
  }, [currentRequest, currentRequestIndex, requests.length, onResponse]);
  
  if (!currentRequest) return null;
  
  return (
    <Box
      position="absolute"
      top={0}
      left={0}
      right={0}
      bottom={0}
      backgroundColor="blackBright"
      justifyContent="center"
      alignItems="center"
    >
      <Box
        flexDirection="column"
        borderStyle="double"
        borderColor="yellow"
        padding={2}
        backgroundColor="black"
        width="80%"
        maxWidth={80}
      >
        {/* 请求标题 */}
        <Box marginBottom={1}>
          <Text color="yellow" bold>
            🔐 权限请求 ({currentRequestIndex + 1}/{requests.length})
          </Text>
        </Box>
        
        {/* 请求详情 */}
        <PermissionRequestDetails request={currentRequest} />
        
        {/* 操作按钮 */}
        <Box marginTop={2} justifyContent="space-around">
          <ActionButton
            label="拒绝 (N)"
            color="red"
            onPress={() => handleResponse({ approved: false })}
          />
          <ActionButton
            label="允许 (Y)"
            color="green"
            onPress={() => handleResponse({ approved: true })}
          />
          <ActionButton
            label="总是允许 (A)"
            color="blue"
            onPress={() => handleResponse({ 
              approved: true, 
              createRule: true 
            })}
          />
        </Box>
        
        {/* 键盘快捷键提示 */}
        <Box marginTop={1}>
          <Text color="gray" dimColor>
            使用 Y/N/A 或方向键选择，Enter确认
          </Text>
        </Box>
      </Box>
    </Box>
  );
};

const PermissionRequestDetails: React.FC<{ request: PermissionRequest }> = ({ 
  request 
}) => {
  return (
    <Box flexDirection="column">
      {/* 工具信息 */}
      <InfoRow 
        label="工具名称" 
        value={request.toolName}
        color="cyan"
      />
      
      {/* 操作描述 */}
      <InfoRow
        label="请求操作"
        value={request.description}
      />
      
      {/* 输入参数 */}
      {request.input && (
        <Box marginTop={1}>
          <Text color="gray">参数:</Text>
          <Box marginLeft={2} flexDirection="column">
            {Object.entries(request.input).map(([key, value]) => (
              <InfoRow
                key={key}
                label={key}
                value={truncateString(JSON.stringify(value), 40)}
                color="white"
              />
            ))}
          </Box>
        </Box>
      )}
      
      {/* 风险评估 */}
      {request.riskLevel && (
        <Box marginTop={1}>
          <RiskIndicator level={request.riskLevel} />
        </Box>
      )}
    </Box>
  );
};
```

### 4. 进度指示和状态组件

```typescript
const StatusBar: React.FC<StatusBarProps> = ({ 
  status, 
  environment, 
  notifications 
}) => {
  const [currentTime, setCurrentTime] = useState(new Date());
  
  // 更新时间显示
  useEffect(() => {
    const timer = setInterval(() => {
      setCurrentTime(new Date());
    }, 1000);
    
    return () => clearInterval(timer);
  }, []);
  
  return (
    <Box
      borderStyle="single"
      borderColor="gray"
      padding={0.5}
      justifyContent="space-between"
    >
      {/* 左侧状态信息 */}
      <Box>
        <StatusIndicator status={status} />
        <Text color="gray"> | </Text>
        <EnvironmentInfo environment={environment} />
      </Box>
      
      {/* 中间通知区域 */}
      <Box flexGrow={1} justifyContent="center">
        {notifications.length > 0 && (
          <NotificationBanner notifications={notifications} />
        )}
      </Box>
      
      {/* 右侧时间和系统信息 */}
      <Box>
        <Text color="gray">
          {currentTime.toLocaleTimeString()}
        </Text>
      </Box>
    </Box>
  );
};

const ProgressIndicator: React.FC<ProgressIndicatorProps> = ({ 
  progress, 
  total, 
  label,
  showPercentage = true,
  showETA = false
}) => {
  const percentage = total > 0 ? Math.round((progress / total) * 100) : 0;
  const barWidth = 30; // 进度条宽度
  const filledWidth = Math.round((percentage / 100) * barWidth);
  
  // 计算ETA
  const eta = showETA ? calculateETA(progress, total) : null;
  
  return (
    <Box flexDirection="column">
      {/* 进度标签 */}
      {label && (
        <Box marginBottom={0.5}>
          <Text>{label}</Text>
        </Box>
      )}
      
      {/* 进度条 */}
      <Box>
        <Text color="green">
          {'█'.repeat(filledWidth)}
        </Text>
        <Text color="gray">
          {'░'.repeat(barWidth - filledWidth)}
        </Text>
        
        {/* 百分比显示 */}
        {showPercentage && (
          <Text color="white" marginLeft={1}>
            {percentage}%
          </Text>
        )}
        
        {/* 数值显示 */}
        <Text color="gray" marginLeft={1}>
          ({progress}/{total})
        </Text>
        
        {/* ETA显示 */}
        {eta && (
          <Text color="blue" marginLeft={1}>
            ETA: {eta}
          </Text>
        )}
      </Box>
    </Box>
  );
};

const LoadingSpinner: React.FC<LoadingSpinnerProps> = ({ 
  type = 'dots',
  text = '处理中...',
  color = 'cyan'
}) => {
  const [frame, setFrame] = useState(0);
  
  const spinnerFrames = {
    dots: ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏'],
    line: ['|', '/', '-', '\\'],
    bounce: ['⠁', '⠂', '⠄', '⠂'],
    clock: ['🕐', '🕑', '🕒', '🕓', '🕔', '🕕', '🕖', '🕗', '🕘', '🕙', '🕚', '🕛']
  };
  
  const frames = spinnerFrames[type];
  
  useEffect(() => {
    const timer = setInterval(() => {
      setFrame(prev => (prev + 1) % frames.length);
    }, 100);
    
    return () => clearInterval(timer);
  }, [frames.length]);
  
  return (
    <Box>
      <Text color={color}>
        {frames[frame]}
      </Text>
      <Text marginLeft={1}>
        {text}
      </Text>
    </Box>
  );
};
```

### 5. 键盘事件处理和导航

```typescript
const useKeyboardNavigation = (
  items: NavigationItem[],
  onSelect?: (item: NavigationItem) => void
) => {
  const [selectedIndex, setSelectedIndex] = useState(0);
  
  const handleInput = useCallback((input: string, key: any) => {
    if (key.upArrow) {
      setSelectedIndex(prev => 
        prev > 0 ? prev - 1 : items.length - 1
      );
    } else if (key.downArrow) {
      setSelectedIndex(prev => 
        prev < items.length - 1 ? prev + 1 : 0
      );
    } else if (key.return && onSelect) {
      onSelect(items[selectedIndex]);
    }
  }, [items, selectedIndex, onSelect]);
  
  useInput(handleInput);
  
  return { selectedIndex, setSelectedIndex };
};

const InteractiveMenu: React.FC<InteractiveMenuProps> = ({ 
  items, 
  onSelect,
  title 
}) => {
  const { selectedIndex } = useKeyboardNavigation(items, onSelect);
  
  return (
    <Box flexDirection="column">
      {title && (
        <Box marginBottom={1}>
          <Text bold color="cyan">{title}</Text>
        </Box>
      )}
      
      {items.map((item, index) => (
        <MenuItem
          key={item.id}
          item={item}
          isSelected={index === selectedIndex}
          onSelect={() => onSelect?.(item)}
        />
      ))}
      
      <Box marginTop={1}>
        <Text color="gray" dimColor>
          使用 ↑/↓ 选择，Enter 确认
        </Text>
      </Box>
    </Box>
  );
};

const MenuItem: React.FC<MenuItemProps> = ({ 
  item, 
  isSelected, 
  onSelect 
}) => {
  return (
    <Box
      paddingX={1}
      backgroundColor={isSelected ? 'blue' : undefined}
    >
      <Text color={isSelected ? 'white' : 'gray'}>
        {isSelected ? '▶ ' : '  '}
        {item.icon && `${item.icon} `}
        {item.label}
      </Text>
      
      {item.description && (
        <Text color="gray" marginLeft={1}>
          - {item.description}
        </Text>
      )}
    </Box>
  );
};

// 全局键盘快捷键处理
const GlobalKeyboardHandler: React.FC<GlobalKeyboardHandlerProps> = ({ 
  onAction 
}) => {
  useInput((input, key) => {
    // Ctrl+C: 中断当前操作
    if (key.ctrl && input === 'c') {
      onAction('interrupt');
    }
    
    // Ctrl+L: 清屏
    if (key.ctrl && input === 'l') {
      onAction('clear');
    }
    
    // Ctrl+D: 退出
    if (key.ctrl && input === 'd') {
      onAction('exit');
    }
    
    // F1: 帮助
    if (key.f1) {
      onAction('help');
    }
    
    // F2: 设置
    if (key.f2) {
      onAction('settings');
    }
  });
  
  return null; // 无渲染组件，只处理事件
};
```

### 6. 响应式布局和自适应

```typescript
const useTerminalDimensions = () => {
  const [dimensions, setDimensions] = useState({
    width: process.stdout.columns || 80,
    height: process.stdout.rows || 24
  });
  
  useEffect(() => {
    const handleResize = () => {
      setDimensions({
        width: process.stdout.columns || 80,
        height: process.stdout.rows || 24
      });
    };
    
    process.stdout.on('resize', handleResize);
    
    return () => {
      process.stdout.off('resize', handleResize);
    };
  }, []);
  
  return dimensions;
};

const ResponsiveLayout: React.FC<ResponsiveLayoutProps> = ({ 
  children,
  breakpoints = { small: 60, medium: 100, large: 140 }
}) => {
  const { width } = useTerminalDimensions();
  
  const getLayoutMode = () => {
    if (width < breakpoints.small) return 'compact';
    if (width < breakpoints.medium) return 'normal';
    if (width < breakpoints.large) return 'wide';
    return 'ultra-wide';
  };
  
  const layoutMode = getLayoutMode();
  
  return (
    <Box flexDirection={layoutMode === 'compact' ? 'column' : 'row'}>
      {React.Children.map(children, (child, index) => {
        if (!React.isValidElement(child)) return child;
        
        // 传递布局模式给子组件
        return React.cloneElement(child, {
          ...child.props,
          layoutMode,
          terminalWidth: width
        });
      })}
    </Box>
  );
};

const AdaptiveTable: React.FC<AdaptiveTableProps> = ({ 
  data, 
  columns,
  layoutMode,
  terminalWidth 
}) => {
  // 根据终端宽度动态调整列宽
  const getColumnWidths = () => {
    const availableWidth = terminalWidth - 4; // 减去边框和padding
    
    if (layoutMode === 'compact') {
      // 紧凑模式：只显示关键列
      return columns
        .filter(col => col.priority === 'high')
        .map(col => Math.floor(availableWidth / 2));
    }
    
    // 正常模式：按权重分配宽度
    const totalWeight = columns.reduce((sum, col) => sum + (col.weight || 1), 0);
    
    return columns.map(col => 
      Math.floor(availableWidth * (col.weight || 1) / totalWeight)
    );
  };
  
  const columnWidths = getColumnWidths();
  const visibleColumns = layoutMode === 'compact' 
    ? columns.filter(col => col.priority === 'high')
    : columns;
  
  return (
    <Box flexDirection="column">
      {/* 表头 */}
      <Box borderStyle="single" borderColor="gray">
        {visibleColumns.map((column, index) => (
          <Box key={column.key} width={columnWidths[index]}>
            <Text bold color="cyan">
              {truncateString(column.title, columnWidths[index] - 2)}
            </Text>
          </Box>
        ))}
      </Box>
      
      {/* 数据行 */}
      {data.map((row, rowIndex) => (
        <Box key={rowIndex} borderStyle="single" borderColor="gray">
          {visibleColumns.map((column, colIndex) => (
            <Box key={column.key} width={columnWidths[colIndex]}>
              <Text>
                {truncateString(
                  String(row[column.key] || ''), 
                  columnWidths[colIndex] - 2
                )}
              </Text>
            </Box>
          ))}
        </Box>
      ))}
    </Box>
  );
};
```

## 关键代码实现

### Markdown渲染器

```typescript
const MarkdownRenderer: React.FC<MarkdownRendererProps> = ({ 
  content,
  maxWidth 
}) => {
  const parseAndRender = (markdown: string) => {
    // 简化的Markdown解析器
    const lines = markdown.split('\n');
    const elements: ReactElement[] = [];
    
    let currentBlock: string[] = [];
    let inCodeBlock = false;
    let codeBlockLanguage = '';
    
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      
      // 代码块处理
      if (line.startsWith('```')) {
        if (inCodeBlock) {
          // 结束代码块
          elements.push(
            <CodeBlock
              key={i}
              language={codeBlockLanguage}
              code={currentBlock.join('\n')}
            />
          );
          currentBlock = [];
          inCodeBlock = false;
        } else {
          // 开始代码块
          codeBlockLanguage = line.slice(3).trim();
          inCodeBlock = true;
        }
        continue;
      }
      
      if (inCodeBlock) {
        currentBlock.push(line);
        continue;
      }
      
      // 标题处理
      if (line.startsWith('#')) {
        const level = line.match(/^#+/)?.[0].length || 1;
        const text = line.replace(/^#+\s*/, '');
        
        elements.push(
          <Heading key={i} level={level}>
            {text}
          </Heading>
        );
        continue;
      }
      
      // 列表处理
      if (line.match(/^\s*[-*+]\s/)) {
        const indent = line.match(/^\s*/)?.[0].length || 0;
        const text = line.replace(/^\s*[-*+]\s/, '');
        
        elements.push(
          <ListItem key={i} indent={indent}>
            {parseInlineElements(text)}
          </ListItem>
        );
        continue;
      }
      
      // 普通段落
      if (line.trim()) {
        elements.push(
          <Paragraph key={i}>
            {parseInlineElements(line)}
          </Paragraph>
        );
      }
    }
    
    return elements;
  };
  
  const parseInlineElements = (text: string): ReactElement[] => {
    const elements: ReactElement[] = [];
    const parts = text.split(/(\*\*.*?\*\*|`.*?`|\[.*?\]\(.*?\))/);
    
    parts.forEach((part, index) => {
      if (part.startsWith('**') && part.endsWith('**')) {
        // 粗体
        elements.push(
          <Text key={index} bold>
            {part.slice(2, -2)}
          </Text>
        );
      } else if (part.startsWith('`') && part.endsWith('`')) {
        // 内联代码
        elements.push(
          <Text key={index} color="yellow" backgroundColor="gray">
            {part.slice(1, -1)}
          </Text>
        );
      } else if (part.match(/\[.*?\]\(.*?\)/)) {
        // 链接
        const match = part.match(/\[(.*?)\]\((.*?)\)/);
        if (match) {
          elements.push(
            <Text key={index} color="blue" underline>
              {match[1]}
            </Text>
          );
        }
      } else {
        // 普通文本
        elements.push(
          <Text key={index}>
            {part}
          </Text>
        );
      }
    });
    
    return elements;
  };
  
  return (
    <Box flexDirection="column">
      {parseAndRender(content)}
    </Box>
  );
};

const CodeBlock: React.FC<CodeBlockProps> = ({ 
  language, 
  code,
  showLineNumbers = true 
}) => {
  const lines = code.split('\n');
  
  return (
    <Box
      flexDirection="column"
      borderStyle="round"
      borderColor="gray"
      padding={1}
      marginY={1}
    >
      {/* 语言标识 */}
      {language && (
        <Box marginBottom={1}>
          <Text color="cyan" bold>
            {language}
          </Text>
        </Box>
      )}
      
      {/* 代码内容 */}
      {lines.map((line, index) => (
        <Box key={index}>
          {showLineNumbers && (
            <Text color="gray" dimColor>
              {String(index + 1).padStart(3, ' ')} 
            </Text>
          )}
          <Text color="white" backgroundColor="black">
            {line || ' '}
          </Text>
        </Box>
      ))}
    </Box>
  );
};
```

### 滚动区域组件

```typescript
const ScrollableArea: React.FC<ScrollableAreaProps> = ({
  children,
  height,
  autoScroll = false,
  onScrollChange
}) => {
  const [scrollOffset, setScrollOffset] = useState(0);
  const [contentHeight, setContentHeight] = useState(0);
  const containerHeight = height === '100%' ? process.stdout.rows - 4 : height;
  
  const canScrollUp = scrollOffset > 0;
  const canScrollDown = scrollOffset < contentHeight - containerHeight;
  
  // 自动滚动到底部
  useEffect(() => {
    if (autoScroll) {
      const maxScroll = Math.max(0, contentHeight - containerHeight);
      setScrollOffset(maxScroll);
    }
  }, [contentHeight, containerHeight, autoScroll]);
  
  // 处理滚动事件
  useInput((input, key) => {
    if (key.upArrow && canScrollUp) {
      setScrollOffset(prev => Math.max(0, prev - 1));
      onScrollChange?.(false); // 手动滚动时关闭自动滚动
    } else if (key.downArrow && canScrollDown) {
      setScrollOffset(prev => 
        Math.min(contentHeight - containerHeight, prev + 1)
      );
    } else if (key.pageUp && canScrollUp) {
      setScrollOffset(prev => Math.max(0, prev - containerHeight));
      onScrollChange?.(false);
    } else if (key.pageDown && canScrollDown) {
      setScrollOffset(prev => 
        Math.min(contentHeight - containerHeight, prev + containerHeight)
      );
    } else if (key.home) {
      setScrollOffset(0);
      onScrollChange?.(false);
    } else if (key.end) {
      setScrollOffset(Math.max(0, contentHeight - containerHeight));
      onScrollChange?.(true);
    }
  });
  
  // 测量内容高度
  const measuredChildren = React.Children.map(children, (child, index) => {
    if (!React.isValidElement(child)) return child;
    
    return React.cloneElement(child, {
      ...child.props,
      onHeightChange: (height: number) => {
        // 累积计算总高度
        setContentHeight(prev => prev + height);
      }
    });
  });
  
  return (
    <Box flexDirection="column" height={containerHeight}>
      {/* 滚动内容区 */}
      <Box 
        flexDirection="column"
        marginTop={-scrollOffset}
        height={contentHeight}
      >
        {measuredChildren}
      </Box>
      
      {/* 滚动指示器 */}
      {(canScrollUp || canScrollDown) && (
        <ScrollIndicator
          position={scrollOffset}
          total={contentHeight}
          visible={containerHeight}
        />
      )}
    </Box>
  );
};

const ScrollIndicator: React.FC<ScrollIndicatorProps> = ({
  position,
  total,
  visible
}) => {
  const percentage = total > 0 ? (position / (total - visible)) * 100 : 0;
  const barHeight = Math.max(1, Math.floor((visible / total) * visible));
  const barPosition = Math.floor((percentage / 100) * (visible - barHeight));
  
  return (
    <Box
      position="absolute"
      right={0}
      top={0}
      height={visible}
      width={1}
    >
      {Array.from({ length: visible }).map((_, index) => (
        <Text
          key={index}
          color={
            index >= barPosition && index < barPosition + barHeight
              ? 'white'
              : 'gray'
          }
        >
          {index >= barPosition && index < barPosition + barHeight ? '█' : '│'}
        </Text>
      ))}
    </Box>
  );
};
```

## 遇到的问题与解决过程

### 问题1：终端尺寸检测不准确

**现象**：在某些终端模拟器中，`process.stdout.columns/rows`返回的尺寸不准确，导致布局错乱。

**排查过程**：
1. 发现不同终端模拟器对尺寸报告的实现不一致
2. 某些SSH连接中尺寸信息传递延迟
3. 窗口大小变化时事件触发时机问题

**解决方案**：
```typescript
class TerminalDimensionDetector {
  private fallbackDimensions = { width: 80, height: 24 };
  private detectionMethods = [
    this.getFromProcess,
    this.getFromEnvironment,
    this.getFromANSIQuery,
    () => this.fallbackDimensions
  ];
  
  async detectDimensions(): Promise<TerminalDimensions> {
    for (const method of this.detectionMethods) {
      try {
        const dimensions = await method();
        if (this.isValidDimensions(dimensions)) {
          return dimensions;
        }
      } catch (error) {
        console.warn(`尺寸检测方法失败:`, error.message);
      }
    }
    
    return this.fallbackDimensions;
  }
  
  private getFromProcess(): TerminalDimensions {
    return {
      width: process.stdout.columns,
      height: process.stdout.rows
    };
  }
  
  private getFromEnvironment(): TerminalDimensions {
    return {
      width: parseInt(process.env.COLUMNS || '80'),
      height: parseInt(process.env.LINES || '24')
    };
  }
  
  private async getFromANSIQuery(): Promise<TerminalDimensions> {
    return new Promise((resolve, reject) => {
      // 发送ANSI查询序列
      process.stdout.write('\x1b[18t');
      
      const timeout = setTimeout(() => {
        process.stdin.off('data', handler);
        reject(new Error('ANSI查询超时'));
      }, 1000);
      
      const handler = (data: Buffer) => {
        const response = data.toString();
        const match = response.match(/\x1b\[8;(\d+);(\d+)t/);
        
        if (match) {
          clearTimeout(timeout);
          process.stdin.off('data', handler);
          
          resolve({
            height: parseInt(match[1]),
            width: parseInt(match[2])
          });
        }
      };
      
      process.stdin.on('data', handler);
    });
  }
  
  private isValidDimensions(dims: TerminalDimensions): boolean {
    return (
      dims &&
      typeof dims.width === 'number' &&
      typeof dims.height === 'number' &&
      dims.width >= 20 &&
      dims.height >= 10 &&
      dims.width <= 500 &&
      dims.height <= 200
    );
  }
}
```

### 问题2：组件重渲染导致的闪烁

**现象**：频繁的状态更新导致整个终端界面闪烁，用户体验很差。

**根因分析**：
- React组件树过深，状态变化导致大范围重渲染
- Ink的渲染机制没有做足够的优化
- 动画和进度更新频率过高

**解决方案**：
```typescript
// 使用React.memo优化组件重渲染
const OptimizedMessageBubble = React.memo<MessageBubbleProps>(({ 
  message, 
  isLast 
}) => {
  // 组件实现
}, (prevProps, nextProps) => {
  // 自定义比较函数
  return (
    prevProps.message.id === nextProps.message.id &&
    prevProps.message.content === nextProps.message.content &&
    prevProps.isLast === nextProps.isLast
  );
});

// 使用节流控制更新频率
const useThrottledState = <T>(
  initialValue: T, 
  delay: number = 100
): [T, React.Dispatch<React.SetStateAction<T>>] => {
  const [value, setValue] = useState(initialValue);
  const [throttledValue, setThrottledValue] = useState(initialValue);
  
  useEffect(() => {
    const timer = setTimeout(() => {
      setThrottledValue(value);
    }, delay);
    
    return () => clearTimeout(timer);
  }, [value, delay]);
  
  return [throttledValue, setValue];
};

// 虚拟化长列表
const VirtualizedMessageList: React.FC<VirtualizedMessageListProps> = ({
  messages,
  height,
  itemHeight = 3
}) => {
  const [startIndex, setStartIndex] = useState(0);
  const visibleCount = Math.ceil(height / itemHeight);
  const endIndex = Math.min(startIndex + visibleCount, messages.length);
  
  const visibleMessages = messages.slice(startIndex, endIndex);
  
  return (
    <Box flexDirection="column">
      {/* 上方占位空间 */}
      {startIndex > 0 && (
        <Box height={startIndex * itemHeight} />
      )}
      
      {/* 可见消息 */}
      {visibleMessages.map((message, index) => (
        <MessageBubble
          key={message.id}
          message={message}
          index={startIndex + index}
        />
      ))}
      
      {/* 下方占位空间 */}
      {endIndex < messages.length && (
        <Box height={(messages.length - endIndex) * itemHeight} />
      )}
    </Box>
  );
};
```

### 问题3：键盘输入事件冲突

**现象**：多个组件同时监听键盘事件时，出现事件冲突和重复处理。

**解决方案**：
```typescript
// 全局键盘事件管理器
class GlobalKeyboardManager {
  private handlers = new Map<string, KeyboardHandler>();
  private currentContext = 'default';
  
  registerHandler(
    context: string, 
    priority: number, 
    handler: KeyboardHandler
  ): void {
    const key = `${context}-${priority}`;
    this.handlers.set(key, handler);
  }
  
  unregisterHandler(context: string, priority: number): void {
    const key = `${context}-${priority}`;
    this.handlers.delete(key);
  }
  
  setContext(context: string): void {
    this.currentContext = context;
  }
  
  handleInput(input: string, key: any): boolean {
    // 按优先级和上下文处理事件
    const relevantHandlers = Array.from(this.handlers.entries())
      .filter(([handlerKey]) => handlerKey.startsWith(this.currentContext))
      .sort(([a], [b]) => {
        const priorityA = parseInt(a.split('-')[1]);
        const priorityB = parseInt(b.split('-')[1]);
        return priorityB - priorityA; // 高优先级优先
      });
    
    for (const [_, handler] of relevantHandlers) {
      const consumed = handler(input, key);
      if (consumed) {
        return true; // 事件被消费，不继续传递
      }
    }
    
    return false;
  }
}

// React Hook封装
const useKeyboardHandler = (
  context: string,
  priority: number,
  handler: KeyboardHandler,
  dependencies: React.DependencyList = []
) => {
  const keyboardManager = useContext(KeyboardManagerContext);
  
  useEffect(() => {
    keyboardManager.registerHandler(context, priority, handler);
    
    return () => {
      keyboardManager.unregisterHandler(context, priority);
    };
  }, [context, priority, ...dependencies]);
};
```

## 可复用经验

### 1. 声明式终端UI设计模式

**核心思想**：将Web前端的组件化思维应用到终端应用开发
```typescript
// 组件组合模式
const AppLayout = () => (
  <Screen>
    <Header>
      <StatusBar />
      <Navigation />
    </Header>
    
    <Main>
      <Sidebar width="20%">
        <FileTree />
      </Sidebar>
      
      <Content>
        <ConversationView />
      </Content>
    </Main>
    
    <Footer>
      <InputArea />
      <Shortcuts />
    </Footer>
  </Screen>
);
```

### 2. 响应式终端布局策略

**适应原则**：
- **小屏幕（<60字符）**：单列布局，隐藏次要信息
- **中等屏幕（60-100字符）**：双列布局，简化侧边栏
- **大屏幕（>100字符）**：多列布局，显示详细信息

### 3. 终端性能优化技巧

**关键策略**：
```typescript
// 1. 减少不必要的重渲染
const MemoizedComponent = React.memo(Component, shallowCompare);

// 2. 虚拟化长列表
const VirtualList = ({ items, height, itemHeight }) => {
  // 只渲染可见区域的项目
};

// 3. 节流状态更新
const useThrottledUpdate = (value, delay) => {
  // 限制更新频率
};

// 4. 延迟非关键渲染
const useDeferredValue = (value) => {
  // React 18的并发特性
};
```

### 4. 跨平台终端兼容性处理

```typescript
class TerminalCompatibility {
  static detectTerminal(): TerminalType {
    const term = process.env.TERM || '';
    const termProgram = process.env.TERM_PROGRAM || '';
    
    if (termProgram.includes('iTerm')) return 'iterm2';
    if (termProgram.includes('VSCode')) return 'vscode';
    if (term.includes('xterm')) return 'xterm';
    
    return 'generic';
  }
  
  static getColorSupport(): ColorSupport {
    // 检测颜色支持级别
    if (process.env.COLORTERM === 'truecolor') {
      return 'truecolor';
    }
    if (process.env.TERM?.includes('256color')) {
      return '256color';
    }
    return 'basic';
  }
  
  static supportsUnicode(): boolean {
    // 检测Unicode支持
    const locale = process.env.LC_ALL || process.env.LANG || '';
    return locale.includes('UTF-8');
  }
}
```

## 适用场景

### 直接适用场景

- **开发者工具**：CLI构建工具、代码生成器、项目脚手架
- **系统管理工具**：服务器监控、日志分析、批量操作工具
- **数据处理工具**：ETL工具、数据迁移、报告生成
- **交互式应用**：问答系统、配置向导、任务管理

### 需要适配的场景

- **Web界面**：将终端组件转换为Web组件
- **桌面应用**：集成到Electron或Tauri应用中
- **移动端**：适配触屏交互和小屏幕显示
- **嵌入式环境**：资源受限的设备上的简化版本

### 技术栈要求

- **React经验**：熟悉React Hooks、组件生命周期、状态管理
- **终端知识**：了解ANSI转义序列、终端兼容性、字符编码
- **事件处理**：键盘事件、鼠标事件、终端resize事件
- **性能优化**：虚拟化、节流防抖、内存管理
- **跨平台开发**：Windows/macOS/Linux终端差异处理
