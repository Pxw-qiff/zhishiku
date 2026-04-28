# 前端UI交互设计-多维度筛选与比价逻辑

**摘要**：在多平台比价系统中，前端需要处理复杂的多维度筛选和实时比价展示逻辑：
**标签**：#前端交互 #多维筛选 #比价逻辑 #状态管理
**创建日期**：2026-04-09
**来源**：项目 中转比价系统

---

## 业务背景

在多平台比价系统中，前端需要处理复杂的多维度筛选和实时比价展示逻辑：

**核心交互需求**：
- **多维度筛选**：平台选择、计费类型、模型搜索、分组类型的组合筛选
- **实时价格对比**：跨平台同模型价格对比，突出显示最低价格
- **分页与性能**：大量模型数据的分页加载和渲染优化
- **状态同步**：筛选条件、选中模型、比价结果的状态管理

**技术约束**：
- 纯JavaScript实现，无框架依赖
- 支持1000+模型的流畅筛选和展示
- 响应时间：筛选操作<100ms，比价查询<500ms
- 兼容性：支持主流浏览器，包括移动端

## 业务规则与数据设计

### 核心状态管理

**全局状态结构**：
```javascript
const globalState = {
    // 筛选条件
    selectedPlatforms: [],        // 选中的平台ID列表
    selectedQuotaTypes: [],       // 选中的计费类型
    searchQuery: '',              // 模型搜索关键词
    selectedGroups: ['default'],  // 选中的分组类型
    
    // 数据状态
    allModels: [],               // 全量模型数据
    filteredModels: [],          // 筛选后的模型数据
    platforms: [],               // 平台列表数据
    groups: [],                  // 分组列表数据
    
    // UI状态
    currentPage: 1,              // 当前页码
    pageSize: 50,               // 每页显示数量
    selectedModel: null,         // 当前选中的模型
    comparisonData: null,        // 比价结果数据
    loading: false               // 加载状态
};
```

### 筛选逻辑设计

**多维度筛选条件**：
```javascript
// 筛选条件优先级：平台 > 计费类型 > 搜索关键词 > 分组
function filterModels(models, filters) {
    return models.filter(model => {
        // 1. 平台筛选
        if (filters.platforms.length > 0) {
            if (!filters.platforms.includes(model.platform_id)) {
                return false;
            }
        }
        
        // 2. 计费类型筛选  
        if (filters.quotaTypes.length > 0) {
            if (!filters.quotaTypes.includes(model.quota_type)) {
                return false;
            }
        }
        
        // 3. 模型名称搜索
        if (filters.searchQuery) {
            const query = filters.searchQuery.toLowerCase();
            if (!model.model_name.toLowerCase().includes(query)) {
                return false;
            }
        }
        
        // 4. 分组可用性检查
        const availableGroups = model.groups?.map(g => g.group_name) || [];
        const hasSelectedGroup = filters.groups.some(g => 
            availableGroups.includes(g)
        );
        if (!hasSelectedGroup) {
            return false;
        }
        
        return true;
    });
}
```

### 比价逻辑规则

**价格排序与高亮策略**：
```javascript
// 计费类型分组比价：避免跨类型无效比较
function calculateBestPrices(comparisonData) {
    const tokenModels = [];   // 按量计费模型
    const callModels = [];    // 按次计费模型
    
    comparisonData.platforms.forEach(platform => {
        if (platform.quota_type === 0) {
            tokenModels.push(platform);
        } else if (platform.quota_type === 1) {
            callModels.push(platform);
        }
    });
    
    // 分别在各计费类型内部找最低价
    const bestTokenPrices = findBestPrices(tokenModels, 'input_price');
    const bestCallPrices = findBestPrices(callModels, 'call_price');
    
    return { bestTokenPrices, bestCallPrices };
}
```

## 完整实现流程

### 1. 页面初始化与数据加载

**启动流程**：
```javascript
window.addEventListener('DOMContentLoaded', async function() {
    showLoading('正在加载数据...');
    
    try {
        // 并行加载基础数据
        const [statsData, platformsData, groupsData] = await Promise.all([
            fetchJson('/api/stats'),
            fetchJson('/api/platforms'),
            fetchJson('/api/groups')
        ]);
        
        // 更新全局状态
        updateGlobalState({
            platforms: platformsData,
            groups: groupsData,
            selectedPlatforms: platformsData.map(p => p.id) // 默认选中所有平台
        });
        
        // 渲染初始界面
        renderPlatformFilter();
        renderQuotaTypeFilter();
        renderGroupFilter();
        renderStatsInfo(statsData);
        
        // 加载模型数据
        await loadModels();
        
    } catch (error) {
        showError('数据加载失败: ' + error.message);
    } finally {
        hideLoading();
    }
});
```

### 2. 筛选器交互实现

**平台选择器**：
```javascript
function renderPlatformFilter() {
    const container = document.getElementById('platform-filter');
    const platforms = getGlobalState().platforms;
    
    container.innerHTML = platforms.map(platform => `
        <label class="platform-checkbox">
            <input type="checkbox" 
                   data-platform-id="${platform.id}"
                   ${getGlobalState().selectedPlatforms.includes(platform.id) ? 'checked' : ''}
                   onchange="handlePlatformChange(${platform.id}, this.checked)">
            <span class="platform-name">${platform.name}</span>
            <span class="platform-currency">${platform.currency}</span>
        </label>
    `).join('');
}

function handlePlatformChange(platformId, checked) {
    const currentSelected = getGlobalState().selectedPlatforms;
    
    const newSelected = checked 
        ? [...currentSelected, platformId]
        : currentSelected.filter(id => id !== platformId);
    
    updateGlobalState({ 
        selectedPlatforms: newSelected,
        currentPage: 1  // 重置分页
    });
    
    applyFilters();
}
```

**搜索框实现**：
```javascript
function setupSearchInput() {
    const searchInput = document.getElementById('model-search');
    let searchTimeout;
    
    searchInput.addEventListener('input', function(e) {
        clearTimeout(searchTimeout);
        
        // 防抖处理：300ms后执行搜索
        searchTimeout = setTimeout(() => {
            const query = e.target.value.trim();
            
            updateGlobalState({ 
                searchQuery: query,
                currentPage: 1
            });
            
            applyFilters();
        }, 300);
    });
    
    // 支持回车键搜索
    searchInput.addEventListener('keypress', function(e) {
        if (e.key === 'Enter') {
            clearTimeout(searchTimeout);
            applyFilters();
        }
    });
}
```

### 3. 分页与性能优化

**虚拟滚动与分页**：
```javascript
function renderModelsList() {
    const { filteredModels, currentPage, pageSize } = getGlobalState();
    
    // 计算分页数据
    const startIndex = (currentPage - 1) * pageSize;
    const endIndex = startIndex + pageSize;
    const pageModels = filteredModels.slice(startIndex, endIndex);
    
    // 渲染模型列表
    const container = document.getElementById('models-list');
    container.innerHTML = pageModels.map(model => `
        <div class="model-item" data-model-name="${model.model_name}">
            <div class="model-header">
                <h3 class="model-name">${model.model_name}</h3>
                <span class="model-type ${model.model_type}">${model.model_type || '通用'}</span>
            </div>
            <div class="model-platforms">
                <span class="platform-count">${model.platform_count} 个平台</span>
                <button class="compare-btn" onclick="showModelComparison('${model.model_name}')">
                    比价
                </button>
            </div>
        </div>
    `).join('');
    
    // 渲染分页器
    renderPagination();
}

function renderPagination() {
    const { filteredModels, currentPage, pageSize } = getGlobalState();
    const totalPages = Math.ceil(filteredModels.length / pageSize);
    
    if (totalPages <= 1) return;
    
    const pagination = document.getElementById('pagination');
    const startPage = Math.max(1, currentPage - 2);
    const endPage = Math.min(totalPages, currentPage + 2);
    
    let paginationHTML = '';
    
    // 上一页
    if (currentPage > 1) {
        paginationHTML += `<button onclick="goToPage(${currentPage - 1})">上一页</button>`;
    }
    
    // 页码
    for (let i = startPage; i <= endPage; i++) {
        const activeClass = i === currentPage ? 'active' : '';
        paginationHTML += `<button class="${activeClass}" onclick="goToPage(${i})">${i}</button>`;
    }
    
    // 下一页
    if (currentPage < totalPages) {
        paginationHTML += `<button onclick="goToPage(${currentPage + 1})">下一页</button>`;
    }
    
    pagination.innerHTML = paginationHTML;
}
```

## 关键代码实现

### 状态管理核心

`@web/app.js:25-50`：
```javascript
// 全局状态管理
let globalState = {
    selectedPlatforms: [],
    selectedQuotaTypes: [],
    searchQuery: '',
    selectedGroups: ['default'],
    allModels: [],
    filteredModels: [],
    platforms: [],
    groups: [],
    currentPage: 1,
    pageSize: 50,
    selectedModel: null,
    comparisonData: null,
    loading: false
};

function getGlobalState() {
    return globalState;
}

function updateGlobalState(updates) {
    Object.assign(globalState, updates);
    
    // 触发状态变更事件
    if (updates.selectedPlatforms || updates.selectedQuotaTypes || 
        updates.searchQuery || updates.selectedGroups) {
        applyFilters();
    }
    
    if (updates.filteredModels) {
        renderModelsList();
    }
}
```

### 筛选逻辑核心

`@web/app.js:180-220`：
```javascript
function applyFilters() {
    const state = getGlobalState();
    
    let filtered = state.allModels.filter(model => {
        // 平台筛选
        if (state.selectedPlatforms.length > 0) {
            const modelPlatforms = model.platforms.map(p => p.platform_id);
            const hasSelectedPlatform = state.selectedPlatforms.some(pid => 
                modelPlatforms.includes(pid)
            );
            if (!hasSelectedPlatform) return false;
        }
        
        // 计费类型筛选
        if (state.selectedQuotaTypes.length > 0) {
            const modelQuotaTypes = [...new Set(model.platforms.map(p => p.quota_type))];
            const hasSelectedQuotaType = state.selectedQuotaTypes.some(qt => 
                modelQuotaTypes.includes(qt)
            );
            if (!hasSelectedQuotaType) return false;
        }
        
        // 搜索关键词筛选
        if (state.searchQuery) {
            const query = state.searchQuery.toLowerCase();
            const matchName = model.model_name.toLowerCase().includes(query);
            const matchVendor = model.platforms.some(p => 
                p.vendor_name.toLowerCase().includes(query)
            );
            if (!matchName && !matchVendor) return false;
        }
        
        return true;
    });
    
    // 按平台数量排序（平台越多排越前）
    filtered.sort((a, b) => b.platform_count - a.platform_count);
    
    updateGlobalState({
        filteredModels: filtered,
        currentPage: 1
    });
}
```

### 比价展示核心

`@web/app.js:350-400`：
```javascript
async function showModelComparison(modelName) {
    const state = getGlobalState();
    showLoading('正在查询价格...');
    
    try {
        const platformIds = state.selectedPlatforms.join(',');
        const response = await fetchJson(`/api/compare?model=${encodeURIComponent(modelName)}&platforms=${platformIds}`);
        
        updateGlobalState({
            selectedModel: modelName,
            comparisonData: response
        });
        
        renderComparisonModal(response);
        
    } catch (error) {
        showError('价格查询失败: ' + error.message);
    } finally {
        hideLoading();
    }
}

function renderComparisonModal(data) {
    const modal = document.getElementById('comparison-modal');
    const content = document.getElementById('comparison-content');
    
    // 按计费类型分组
    const tokenPlatforms = data.platforms.filter(p => p.quota_type === 0);
    const callPlatforms = data.platforms.filter(p => p.quota_type === 1);
    
    let contentHTML = `
        <div class="comparison-header">
            <h2>模型比价 - ${data.model_name}</h2>
            <button class="close-btn" onclick="closeComparisonModal()">×</button>
        </div>
    `;
    
    // 渲染按量计费比价表格
    if (tokenPlatforms.length > 0) {
        contentHTML += renderTokenPricingTable(tokenPlatforms);
    }
    
    // 渲染按次计费比价表格
    if (callPlatforms.length > 0) {
        contentHTML += renderCallPricingTable(callPlatforms);
    }
    
    content.innerHTML = contentHTML;
    modal.style.display = 'block';
}

function renderTokenPricingTable(platforms) {
    const state = getGlobalState();
    
    let tableHTML = `
        <div class="pricing-section">
            <h3>按量计费 (Token)</h3>
            <table class="pricing-table">
                <thead>
                    <tr>
                        <th>平台</th>
                        ${state.selectedGroups.map(group => `<th>${group}</th>`).join('')}
                    </tr>
                </thead>
                <tbody>
    `;
    
    platforms.forEach(platform => {
        tableHTML += `<tr>`;
        tableHTML += `<td class="platform-cell">
            <span class="platform-name">${platform.platform_name}</span>
            <span class="vendor-name">${platform.vendor_name}</span>
        </td>`;
        
        state.selectedGroups.forEach(groupName => {
            const group = platform.groups.find(g => g.group_name === groupName);
            if (group) {
                const inputPrice = group.input_price;
                const outputPrice = group.output_price;
                const currency = platform.currency;
                
                // 判断是否为最低价
                const isLowest = isLowestPrice(platforms, groupName, 'input_price', inputPrice);
                const priceClass = isLowest ? 'lowest-price' : '';
                
                tableHTML += `
                    <td class="price-cell ${priceClass}">
                        <div class="price-input">输入: ${inputPrice.toFixed(4)} ${currency}</div>
                        <div class="price-output">输出: ${outputPrice.toFixed(4)} ${currency}</div>
                    </td>
                `;
            } else {
                tableHTML += `<td class="price-cell unavailable">不支持</td>`;
            }
        });
        
        tableHTML += `</tr>`;
    });
    
    tableHTML += `
                </tbody>
            </table>
        </div>
    `;
    
    return tableHTML;
}
```

### 最低价格高亮逻辑

`@web/app.js:450-480`：
```javascript
function isLowestPrice(platforms, groupName, priceType, currentPrice) {
    if (currentPrice === null || currentPrice === undefined) return false;
    
    const prices = platforms
        .map(p => {
            const group = p.groups.find(g => g.group_name === groupName);
            return group ? group[priceType] : null;
        })
        .filter(price => price !== null && price !== undefined);
    
    if (prices.length === 0) return false;
    
    const minPrice = Math.min(...prices);
    return Math.abs(currentPrice - minPrice) < 0.0001; // 浮点数精度处理
}

function highlightBestPrices() {
    const comparisonData = getGlobalState().comparisonData;
    if (!comparisonData) return;
    
    // 移除之前的高亮
    document.querySelectorAll('.lowest-price').forEach(el => {
        el.classList.remove('lowest-price');
    });
    
    // 重新计算并高亮最低价
    const state = getGlobalState();
    state.selectedGroups.forEach(groupName => {
        const tokenPlatforms = comparisonData.platforms.filter(p => p.quota_type === 0);
        const callPlatforms = comparisonData.platforms.filter(p => p.quota_type === 1);
        
        // 高亮按量计费最低价
        highlightLowestInGroup(tokenPlatforms, groupName, 'input_price');
        
        // 高亮按次计费最低价  
        highlightLowestInGroup(callPlatforms, groupName, 'call_price');
    });
}
```

## 遇到的问题与解决过程

### 问题1：跨计费类型价格比较的业务逻辑错误

**场景**：用户看到按量计费(¥/1M tokens)和按次计费(¥/次)混在一起比较，产生误导

**业务分析**：
- 按量计费：价格与输入输出token数量相关
- 按次计费：固定单次调用费用，不考虑token数量
- 两种计费方式无法直接比较价格高低

**解决方案**：
```javascript
// 按计费类型分组显示，避免无效比较
function groupPlatformsByQuotaType(platforms) {
    const tokenBased = platforms.filter(p => p.quota_type === 0);
    const callBased = platforms.filter(p => p.quota_type === 1);
    
    return { tokenBased, callBased };
}

// 在各自组内比较最低价
function findLowestInGroup(platforms, priceField) {
    const validPrices = platforms
        .map(p => p.groups.find(g => g[priceField] !== null))
        .filter(Boolean);
    
    if (validPrices.length === 0) return null;
    
    return Math.min(...validPrices.map(g => g[priceField]));
}
```

### 问题2：大数据量筛选的性能问题

**场景**：1000+模型数据的实时筛选导致界面卡顿

**性能分析**：
- 每次输入都触发全量筛选，复杂度O(n)
- DOM频繁重绘导致视觉延迟
- 没有防抖处理，无效计算过多

**优化策略**：
```javascript
// 1. 防抖处理
let filterTimeout;
function debouncedApplyFilters() {
    clearTimeout(filterTimeout);
    filterTimeout = setTimeout(applyFilters, 200);
}

// 2. 索引预处理
const modelIndexes = {
    byName: new Map(),      // 模型名称索引
    byVendor: new Map(),    // 供应商索引
    byPlatform: new Map()   // 平台索引
};

function buildIndexes(models) {
    models.forEach(model => {
        // 构建搜索索引，提升筛选性能
        const searchText = `${model.model_name} ${model.vendor_name}`.toLowerCase();
        modelIndexes.byName.set(searchText, model);
    });
}

// 3. 虚拟滚动
function renderVisibleModels() {
    const container = document.getElementById('models-list');
    const scrollTop = container.scrollTop;
    const containerHeight = container.clientHeight;
    
    // 只渲染可见区域的模型
    const startIndex = Math.floor(scrollTop / ITEM_HEIGHT);
    const endIndex = Math.min(startIndex + Math.ceil(containerHeight / ITEM_HEIGHT) + 5, filteredModels.length);
    
    renderModelsRange(startIndex, endIndex);
}
```

### 问题3：状态同步和组件通信

**场景**：筛选器变更后，其他组件状态未同步更新

**根本原因**：缺乏统一的状态管理机制，组件间耦合度高

**解决方案**：
```javascript
// 事件驱动的状态管理
const StateManager = {
    listeners: new Map(),
    
    subscribe(event, callback) {
        if (!this.listeners.has(event)) {
            this.listeners.set(event, []);
        }
        this.listeners.get(event).push(callback);
    },
    
    emit(event, data) {
        const callbacks = this.listeners.get(event) || [];
        callbacks.forEach(callback => callback(data));
    }
};

// 组件注册状态监听
StateManager.subscribe('filtersChanged', () => {
    renderModelsList();
    updateUrlParams();
    trackUserAction('filter_applied');
});

StateManager.subscribe('modelSelected', (modelName) => {
    showModelComparison(modelName);
    trackUserAction('model_compared', { model: modelName });
});
```

## 可复用经验

### 1. 多维度筛选器设计模式

**核心思想**：将复杂筛选拆解为独立的筛选维度，组合使用

**设计原则**：
```javascript
const FilterDimensions = {
    platforms: {
        type: 'multiSelect',
        field: 'platform_id',
        operator: 'includes'
    },
    quotaTypes: {
        type: 'multiSelect', 
        field: 'quota_type',
        operator: 'includes'
    },
    search: {
        type: 'text',
        fields: ['model_name', 'vendor_name'],
        operator: 'contains'
    }
};

function applyDimensionFilter(models, dimension, value) {
    switch (dimension.type) {
        case 'multiSelect':
            return models.filter(m => value.includes(m[dimension.field]));
        case 'text':
            return models.filter(m => 
                dimension.fields.some(field => 
                    m[field].toLowerCase().includes(value.toLowerCase())
                )
            );
    }
}
```

### 2. 分组比价的业务逻辑模式

**避免跨单位比较**：
```javascript
// 按业务维度分组比较，而非技术维度
function groupForComparison(data, groupBy) {
    const groups = new Map();
    
    data.forEach(item => {
        const key = item[groupBy];
        if (!groups.has(key)) {
            groups.set(key, []);
        }
        groups.get(key).push(item);
    });
    
    return groups;
}

// 组内排序并标记最优选择
function markBestInGroup(group, compareField, isHigherBetter = false) {
    const sorted = group.sort((a, b) => 
        isHigherBetter ? b[compareField] - a[compareField] : a[compareField] - b[compareField]
    );
    
    if (sorted.length > 0) {
        sorted[0].isBest = true;
    }
    
    return sorted;
}
```

### 3. 前端性能优化策略

**数据处理优化**：
```javascript
// 1. 防抖处理用户输入
function debounce(func, wait) {
    let timeout;
    return function executedFunction(...args) {
        const later = () => {
            clearTimeout(timeout);
            func(...args);
        };
        clearTimeout(timeout);
        timeout = setTimeout(later, wait);
    };
}

// 2. 分页渲染大数据集
function renderWithPagination(data, pageSize = 50) {
    const totalPages = Math.ceil(data.length / pageSize);
    let currentPage = 1;
    
    function renderPage(page) {
        const start = (page - 1) * pageSize;
        const end = start + pageSize;
        return data.slice(start, end);
    }
    
    return { renderPage, totalPages };
}

// 3. 缓存计算结果
const Cache = new Map();
function memoize(fn, keyGenerator) {
    return function(...args) {
        const key = keyGenerator ? keyGenerator(...args) : JSON.stringify(args);
        
        if (Cache.has(key)) {
            return Cache.get(key);
        }
        
        const result = fn.apply(this, args);
        Cache.set(key, result);
        return result;
    };
}
```

### 4. 用户体验优化

**反馈与引导**：
```javascript
// 加载状态管理
function showLoading(message = '加载中...') {
    const loader = document.getElementById('loading-indicator');
    loader.textContent = message;
    loader.style.display = 'block';
}

// 空状态处理
function showEmptyState(message, actionText, actionCallback) {
    return `
        <div class="empty-state">
            <p>${message}</p>
            ${actionText ? `<button onclick="${actionCallback}">${actionText}</button>` : ''}
        </div>
    `;
}

// 错误处理与重试
function handleError(error, retryCallback) {
    const errorMsg = `
        <div class="error-message">
            <p>操作失败: ${error.message}</p>
            <button onclick="${retryCallback}">重试</button>
        </div>
    `;
    showNotification(errorMsg, 'error');
}
```

## 适用场景

### 直接适用
- **商品比价系统**：电商平台价格对比、促销活动筛选
- **服务商选择系统**：云服务、SaaS产品的功能和价格对比  
- **招聘平台**：职位筛选、薪资范围比较、技能匹配
- **房产租售平台**：房源筛选、价格区间、地段比较

### 参考适用
- **数据分析看板**：多维度数据筛选和可视化展示
- **内容管理系统**：文章分类、标签筛选、状态管理
- **客户关系管理**：客户分组、状态跟踪、批量操作

### 核心价值

通过多维度筛选与比价逻辑的前端交互设计，实现了：

- **用户体验优化**：流畅的筛选操作，直观的比价展示
- **业务逻辑准确**：避免跨类型无效比较，确保结果可信
- **性能表现良好**：支持大数据量的实时筛选和渲染
- **扩展性强**：模块化设计，易于添加新的筛选维度

这种前端交互模式特别适合需要复杂筛选和多维比较的业务场景，通过合理的状态管理和性能优化，提供了良好的用户体验和可靠的业务功能。

## 相关页面

