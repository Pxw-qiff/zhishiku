# Ink React终端渲染系统 — 关键代码实现

**摘要**：Ink React终端渲染系统的关键代码实现部分。
**标签**：#React #终端UI #CLI界面 #组件化设计
**创建日期**：2026-04-09
**来源**：从 [[ink-react终端渲染系统]] 拆分

---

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


## 相关页面
- [[ink-react终端渲染系统]] — 总览