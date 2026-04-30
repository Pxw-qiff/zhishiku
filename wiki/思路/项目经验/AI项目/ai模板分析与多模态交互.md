---
title: AI模板分析与多模态交互
category: 项目经验
direction: AI项目
project: PPT-AI-Bot
tags:
  - 模板分析
  - 多模态AI
  - Vision API
  - 图片压缩
  - 风格提取
scenes:
  - AI图片理解与风格提取
  - PPT模板智能分析
  - 多模态AI交互
pitfalls:
  - Vision API token超限
  - AI风格分析结果不稳定
created: 2026-04-09
complexity: ⭐⭐⭐⭐
capabilities:
  - AI图片理解与风格提取
  - PPT模板智能分析
---
## 业务背景

用户上传PPT模板或参考图片后，系统需要通过AI分析提取其视觉风格，生成对应的风格提示词用于后续PPT生成。这涉及多模态AI交互（图片+文本）、图片预处理压缩、两种分析模式（快速拆解vs精准拆解）的智能选择。

**核心挑战：**

- 如何将用户上传的图片有效传递给AI进行风格分析？
- 如何处理大尺寸图片导致的token超限和传输超时？
- 快速拆解与精准拆解两种模式如何选择和实现？
- 如何保证AI提取的风格信息足够详细且可复现？
- 如何处理不同类型文件（PPT、图片）的分析流程差异？

**业务约束：**

- 上传图片大小限制100MB，但传输给AI需要压缩到72KB以内
- AI分析必须支持中文字体识别和色彩提取
- 分析失败时必须有明确的错误信息和重试机制
- 生成的风格提示词要能直接用于PPT生成流程
- 支持用户手动编辑风格提示词，跳过AI分析

## 业务规则与数据设计

### 模板分析模式配置

```python
TEMPLATE_ANALYSIS_MODES = {
    "quick": {
        "name": "快速拆解模式",
        "description": "多图统一分析，AI自主设计5种页面类型",
        "input": "1-N张参考图片",
        "output": "统一风格的5种页面提示词",
        "适用场景": "风格统一的模板，追求效率"
    },
    "precise": {
        "name": "精准拆解模式", 
        "description": "按页面类型分别分析，精确提取布局",
        "input": "5张固定类型图片（封面/目录/章节/正文/结束）",
        "output": "每种页面类型的精确提示词",
        "适用场景": "复杂模板，追求精度"
    }
}

# 页面类型标准定义
STANDARD_PAGE_TYPES = {
    "cover": "封面页",
    "toc": "目录页", 
    "section_divider": "章节页",
    "content": "正文页",
    "ending": "结束页"
}
```

### 图片压缩策略

```python
# AI Vision API图片限制
IMAGE_CONSTRAINTS = {
    "max_side": 768,           # 最长边限制
    "min_side": 384,           # 最短边保证
    "target_bytes": 72 * 1024, # 目标大小72KB
    "scale_steps": [1.0, 0.85, 0.7, 0.55],  # 缩放比例阶梯
    "quality_steps": [72, 62, 52, 42, 36, 30]  # JPEG质量阶梯
}

# 模板分析数据结构
TemplateRecord = {
    "id": "user-xxxx",
    "name": "商务正式模板",
    "upload_mode": "quick|precise",
    "analysis_status": "analyzing|completed|failed",
    "style_prompt": "...",  # AI分析结果
    "config": {...},        # 视觉配置
    "page_type_images": {...}  # 精准模式的分类图片
}
```

## 完整实现流程

### 1. 多模态上传与分析决策

```mermaid
graph TD
    A[用户上传模板文件] --> B{文件类型判断}
    B -->|图片文件| C[图片模式分析]
    B -->|PPT文件| D[PPT结构提取]
    
    C --> E{上传方式判断}
    E -->|快速模式：多图| F[统一风格分析]
    E -->|精准模式：分类图| G[按类型精准分析]
    E -->|提供提示词| H[跳过AI分析]
    
    D --> I[PPT内容提取分析]
    F --> J[生成统一风格提示词]
    G --> K[生成分类风格提示词]
    I --> J
    H --> L[直接保存提示词]
    J --> M[保存分析结果]
    K --> M
    L --> M
```

**上传接口实现：**

```python
@router.post("/upload/quick", summary="快速拆解模式")
async def upload_template_quick(
    background_tasks: BackgroundTasks,
    name: str = Form(...),
    category: str = Form("custom"),
    cover: UploadFile = File(...),  # 封面图（必传）
    style_prompt: str = Form(""),   # 可选：直接提供提示词
    files: list[UploadFile] = File([]),  # 参考图片列表
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """快速拆解：多张参考图统一分析或直接提供风格提示词"""
    
    # 1. 检查上传配额
    await _check_upload_quota(db, user)
    
    # 2. 保存上传的图片文件
    template_id = f"user-{uuid.uuid4().hex[:12]}"
    cover_url = await _save_cover_image(cover, template_id)
    ref_paths = await _save_reference_images(files, template_id)
    
    # 3. 判断分析策略
    direct_prompt = style_prompt.strip()
    need_ai_analysis = not direct_prompt and len(ref_paths) > 0
    
    # 4. 创建模板记录
    template = Template(
        id=template_id,
        name=name,
        category=category,
        upload_mode="quick",
        style_prompt=direct_prompt if direct_prompt else None,
        analysis_status="completed" if direct_prompt else (
            "analyzing" if need_ai_analysis else "pending"
        ),
        cover_image_url=cover_url,
        user_id=user.id,
        source_type="uploaded"
    )
    db.add(template)
    await db.commit()
    
    # 5. 启动后台AI分析任务
    if need_ai_analysis:
        background_tasks.add_task(
            _analyze_template_style_quick, template_id, ref_paths
        )
    
    return {
        "id": template_id,
        "analysis_status": template.analysis_status,
        "message": "风格提示词已保存" if direct_prompt else "AI正在分析风格..."
    }
```

### 2. 图片压缩与编码优化

```mermaid
graph TD
    A[原始上传图片] --> B[格式标准化]
    B --> C[EXIF信息处理]
    C --> D[透明度处理]
    D --> E[尺寸阶梯压缩]
    E --> F[质量阶梯压缩]
    F --> G{大小是否达标?}
    G -->|是| H[Base64编码]
    G -->|否| I[降低质量继续压缩]
    I --> G
    H --> J[返回Vision API格式]
```

**智能压缩核心实现：**

```python
def _encode_image_to_base64(file_path: str) -> dict:
    """智能图片压缩编码，优化AI Vision API传输"""
    original_size = os.path.getsize(file_path)
    
    try:
        with Image.open(file_path) as image:
            # 1. 图片标准化处理
            normalized = _normalize_image_for_ai(image)
            
            best_result = {
                "data": b"",
                "size": normalized.size,
                "quality": 30,
                "compressed_size": float('inf')
            }
            
            # 2. 多级压缩策略
            for scale in IMAGE_CONSTRAINTS["scale_steps"]:
                # 缩放处理
                candidate = normalized.copy()
                target_side = max(
                    IMAGE_CONSTRAINTS["min_side"],
                    int(IMAGE_CONSTRAINTS["max_side"] * scale)
                )
                candidate.thumbnail((target_side, target_side), Image.Resampling.LANCZOS)
                
                # 质量压缩
                for quality in IMAGE_CONSTRAINTS["quality_steps"]:
                    compressed_bytes = _render_jpeg_bytes(candidate, quality)
                    
                    # 更新最佳结果
                    if len(compressed_bytes) < best_result["compressed_size"]:
                        best_result.update({
                            "data": compressed_bytes,
                            "size": candidate.size,
                            "quality": quality,
                            "compressed_size": len(compressed_bytes)
                        })
                    
                    # 达到目标大小则退出
                    if len(compressed_bytes) <= IMAGE_CONSTRAINTS["target_bytes"]:
                        break
                
                if best_result["compressed_size"] <= IMAGE_CONSTRAINTS["target_bytes"]:
                    break
            
            # 3. 生成Vision API格式
            img_data = base64.b64encode(best_result["data"]).decode("utf-8")
            
            logger.info(
                f"图片压缩完成: {original_size} -> {best_result['compressed_size']} bytes, "
                f"尺寸: {normalized.size} -> {best_result['size']}, "
                f"质量: {best_result['quality']}"
            )
            
            return {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{img_data}"}
            }
            
    except Exception as e:
        logger.warning(f"图片压缩失败，使用原图编码: {e}")
        # 回退到原图直接编码
        with open(file_path, "rb") as f:
            raw_data = base64.b64encode(f.read()).decode("utf-8")
        mime_type = _get_image_mime_type(file_path)
        return {
            "type": "image_url", 
            "image_url": {"url": f"data:{mime_type};base64,{raw_data}"}
        }

def _normalize_image_for_ai(image: Image.Image) -> Image.Image:
    """图片AI分析预处理：旋转修正、透明度处理、格式统一"""
    
    # 1. EXIF旋转修正
    normalized = ImageOps.exif_transpose(image)
    
    # 2. 透明度处理：转为白色背景
    if normalized.mode in ("RGBA", "LA"):
        background = Image.new("RGB", normalized.size, (255, 255, 255))
        if normalized.mode == "RGBA":
            background.paste(normalized.convert("RGB"), mask=normalized.getchannel("A"))
        else:
            background.paste(normalized.convert("RGB"))
        return background
    
    # 3. 统一转为RGB格式
    if normalized.mode != "RGB":
        return normalized.convert("RGB")
    
    return normalized
```

### 3. 多模态AI分析引擎

```python
class MultimodalTemplateAnalyzer:
    """多模态模板分析器：图片+文本AI分析"""
    
    def __init__(self, ai_service: AIModelService):
        self.ai_service = ai_service
        
    async def analyze_quick_mode(self, template_id: str, image_paths: List[str]) -> str:
        """快速拆解模式：多图统一分析"""
        
        # 1. 加载系统提示词
        system_prompt = await self._load_analysis_system_prompt()
        
        # 2. 构建多模态消息
        user_content = [
            {
                "type": "text",
                "text": self._build_quick_mode_instruction(len(image_paths))
            }
        ]
        
        # 3. 添加所有参考图片（压缩后）
        for image_path in image_paths:
            if os.path.exists(image_path):
                encoded_image = _encode_image_to_base64(image_path)
                user_content.append(encoded_image)
        
        # 4. AI分析调用
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content}
        ]
        
        response = await self.ai_service.chat(messages=messages)
        style_prompt = response.get("content", "")
        
        # 5. 验证生成的提示词质量
        if not self._validate_style_prompt(style_prompt):
            raise ValueError("生成的风格提示词不完整")
        
        logger.info(f"快速模式分析完成: template={template_id}, images={len(image_paths)}")
        return style_prompt
    
    async def analyze_precise_mode(
        self, 
        template_id: str, 
        page_type_paths: Dict[str, str]
    ) -> str:
        """精准拆解模式：按页面类型分别分析"""
        
        system_prompt = await self._load_analysis_system_prompt()
        
        # 构建带页面类型标签的消息
        user_content = [
            {
                "type": "text", 
                "text": self._build_precise_mode_instruction()
            }
        ]
        
        # 按标准顺序添加各类型页面的参考图
        for page_type in ["cover", "toc", "section_divider", "content", "ending"]:
            image_path = page_type_paths.get(page_type)
            if image_path and os.path.exists(image_path):
                # 添加类型标签
                type_label = STANDARD_PAGE_TYPES[page_type]
                user_content.append({
                    "type": "text",
                    "text": f"\n[{type_label}] 参考图："
                })
                
                # 添加压缩后的图片
                encoded_image = _encode_image_to_base64(image_path)
                user_content.append(encoded_image)
        
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content}
        ]
        
        response = await self.ai_service.chat(messages=messages)
        style_prompt = response.get("content", "")
        
        logger.info(f"精准模式分析完成: template={template_id}")
        return style_prompt
    
    def _build_quick_mode_instruction(self, image_count: int) -> str:
        """构建快速模式的AI指令"""
        return f"""
【模式A：快速拆解模式】
以下是 {image_count} 张参考图片，请从中提取统一的视觉风格，
并自主设计全部5种标准页面类型（封面页、目录页、章节页、正文页、结束页）的布局。

请分析以下要素：
1. **配色方案**：主色、辅色、强调色、背景色、文字色
2. **字体排版**：标题字体、正文字体、字号层级
3. **布局风格**：对齐方式、间距规律、装饰元素
4. **设计理念**：商务/科技/创意/教育/简约等风格倾向

按照系统提示词中的模板格式，直接输出纯提示词Markdown文档。
不要输出任何说明、解释或开场白。
"""
    
    def _validate_style_prompt(self, style_prompt: str) -> bool:
        """验证生成的风格提示词质量"""
        required_sections = [
            "## 配色方案",
            "## 字体排版", 
            "## 封面页",
            "## 正文页"
        ]
        
        # 检查必需章节
        missing_sections = [
            section for section in required_sections
            if section not in style_prompt
        ]
        
        if missing_sections:
            logger.warning(f"风格提示词缺少必需章节: {missing_sections}")
            return False
        
        # 检查内容长度
        if len(style_prompt) < 1000:
            logger.warning("风格提示词过短，可能不够详细")
            return False
        
        return True
```

### 4. PPT文件结构分析

```python
def _extract_ppt_description(file_path: str) -> str:
    """从PPT文件提取结构化描述，供AI分析"""
    try:
        from pptx import Presentation
        
        prs = Presentation(file_path)
        description_parts = []
        
        # 基础信息
        width_inch = prs.slide_width.inches
        height_inch = prs.slide_height.inches
        description_parts.append(f"幻灯片尺寸: {width_inch:.1f} x {height_inch:.1f} 英寸")
        description_parts.append(f"总页数: {len(prs.slides)}")
        
        # 分析每页结构（限制前5页）
        for idx, slide in enumerate(prs.slides[:5]):
            slide_info = [f"\n--- 第{idx + 1}页结构分析 ---"]
            
            # 背景信息
            if hasattr(slide.background, 'fill') and slide.background.fill:
                slide_info.append(f"背景类型: {slide.background.fill.type}")
            
            # 形状和文本分析
            shape_count_by_type = {}
            text_samples = []
            
            for shape in slide.shapes:
                shape_type = str(shape.shape_type)
                shape_count_by_type[shape_type] = shape_count_by_type.get(shape_type, 0) + 1
                
                # 提取文本样式信息
                if hasattr(shape, 'text_frame') and shape.text_frame:
                    for paragraph in shape.text_frame.paragraphs:
                        text = paragraph.text.strip()
                        if text and len(text_samples) < 3:  # 最多3个文本样本
                            font_info = self._extract_font_info(paragraph)
                            text_samples.append(f'"{text}" {font_info}')
            
            # 汇总本页信息
            if shape_count_by_type:
                slide_info.append(f"形状统计: {dict(shape_count_by_type)}")
            if text_samples:
                slide_info.append("文本样本:")
                slide_info.extend(f"  {sample}" for sample in text_samples)
            
            description_parts.extend(slide_info)
        
        if len(prs.slides) > 5:
            description_parts.append(f"\n... 还有 {len(prs.slides) - 5} 页未详细分析")
        
        return "\n".join(description_parts)
        
    except Exception as e:
        logger.error(f"PPT文件分析失败: {e}")
        return f"PPT文件分析失败: {str(e)}"

def _extract_font_info(self, paragraph) -> str:
    """提取段落字体信息"""
    if not paragraph.runs:
        return "[无字体信息]"
    
    run = paragraph.runs[0]
    info_parts = []
    
    if run.font.size:
        info_parts.append(f"字号:{run.font.size.pt}pt")
    if run.font.bold:
        info_parts.append("粗体")
    if run.font.color and hasattr(run.font.color, 'rgb') and run.font.color.rgb:
        info_parts.append(f"颜色:#{run.font.color.rgb}")
    if run.font.name:
        info_parts.append(f"字体:{run.font.name}")
    
    return f"[{', '.join(info_parts)}]" if info_parts else "[默认格式]"
```

## 关键代码实现

### 异步分析任务管理

```python
class TemplateAnalysisTaskManager:
    """模板分析任务管理器：后台异步执行AI分析"""
    
    def __init__(self):
        self.active_tasks = {}  # 跟踪正在执行的分析任务
        
    async def start_analysis_task(
        self, 
        template_id: str, 
        analysis_mode: str,
        input_data: dict
    ) -> str:
        """启动分析任务"""
        
        task_id = f"analysis_{template_id}_{int(time.time())}"
        
        # 创建异步任务
        if analysis_mode == "quick":
            task = asyncio.create_task(
                self._execute_quick_analysis(template_id, input_data)
            )
        elif analysis_mode == "precise":
            task = asyncio.create_task(
                self._execute_precise_analysis(template_id, input_data)
            )
        else:
            raise ValueError(f"不支持的分析模式: {analysis_mode}")
        
        self.active_tasks[task_id] = {
            "task": task,
            "template_id": template_id,
            "mode": analysis_mode,
            "started_at": time.time()
        }
        
        # 设置任务完成回调
        task.add_done_callback(lambda t: self._on_task_complete(task_id, t))
        
        return task_id
    
    async def _execute_quick_analysis(self, template_id: str, input_data: dict):
        """执行快速分析"""
        try:
            analyzer = MultimodalTemplateAnalyzer(AIModelService())
            image_paths = input_data.get("image_paths", [])
            
            style_prompt = await analyzer.analyze_quick_mode(template_id, image_paths)
            
            # 更新数据库
            await _update_template_status(
                template_id, 
                style_prompt=style_prompt,
                status="completed"
            )
            
        except Exception as e:
            logger.error(f"快速分析任务失败: {template_id}, {e}")
            await _update_template_status(template_id, status="failed")
    
    def _on_task_complete(self, task_id: str, task: asyncio.Task):
        """任务完成回调"""
        task_info = self.active_tasks.pop(task_id, {})
        duration = time.time() - task_info.get("started_at", 0)
        
        if task.exception():
            logger.error(f"分析任务异常完成: {task_id}, 耗时: {duration:.1f}s, 异常: {task.exception()}")
        else:
            logger.info(f"分析任务正常完成: {task_id}, 耗时: {duration:.1f}s")
```

### 风格提示词模板系统

```python
class StylePromptTemplate:
    """风格提示词模板系统：标准化AI分析输出格式"""
    
    TEMPLATE_STRUCTURE = """
# PPT模板风格提示词

## 整体设计理念
{design_philosophy}

## 配色方案
- **主色调**: {primary_color} - {primary_usage}
- **辅助色**: {secondary_color} - {secondary_usage}
- **强调色**: {accent_color} - {accent_usage}
- **背景色**: {background_color}
- **文字主色**: {text_primary}
- **文字辅色**: {text_secondary}

## 字体排版
- **标题字体**: {heading_font}
- **正文字体**: {body_font}
- **字号层级**: H1({h1_size}px) / H2({h2_size}px) / 正文({body_size}px)

## 封面页设计
{cover_page_layout}

## 目录页设计  
{toc_page_layout}

## 章节页设计
{section_page_layout}

## 正文页设计
{content_page_layout}

## 结束页设计
{ending_page_layout}

## 通用设计规范
- 画布尺寸：1920×1080像素（16:9横屏）
- 页边距：{margin_specs}
- 装饰元素：{decoration_specs}
"""
    
    def validate_and_enhance_prompt(self, raw_prompt: str) -> str:
        """验证并增强AI生成的风格提示词"""
        
        # 检查结构完整性
        missing_sections = self._check_required_sections(raw_prompt)
        if missing_sections:
            raw_prompt = self._add_missing_sections(raw_prompt, missing_sections)
        
        # 标准化颜色格式
        enhanced_prompt = self._standardize_color_format(raw_prompt)
        
        # 添加技术规范
        enhanced_prompt = self._add_technical_specs(enhanced_prompt)
        
        return enhanced_prompt
    
    def _check_required_sections(self, prompt: str) -> List[str]:
        """检查必需章节"""
        required = ["配色方案", "字体排版", "封面页", "正文页"]
        missing = []
        
        for section in required:
            if f"## {section}" not in prompt and f"# {section}" not in prompt:
                missing.append(section)
        
        return missing
    
    def _standardize_color_format(self, prompt: str) -> str:
        """标准化颜色格式为十六进制"""
        
        # 颜色名称到十六进制映射
        color_map = {
            "蓝色": "#2563EB", "红色": "#DC2626", "绿色": "#059669",
            "橙色": "#EA580C", "紫色": "#7C3AED", "灰色": "#6B7280",
            "黑色": "#000000", "白色": "#FFFFFF"
        }
        
        standardized = prompt
        for color_name, hex_value in color_map.items():
            # 替换颜色描述为具体十六进制值
            pattern = rf"{color_name}[^#]*?(?=[\s，。])"
            standardized = re.sub(pattern, f"{color_name}({hex_value})", standardized)
        
        return standardized
```

## 遇到的问题与解决过程

### 问题1：Vision API token超限

**现象：** 上传高清图片时，压缩后仍然导致Vision API请求超过token限制

**解决方案：** 自适应压缩算法

```python
def _adaptive_compression_for_vision(self, image_path: str) -> dict:
    """自适应压缩：根据Vision API限制动态调整"""
    
    # 预估token消耗（粗略计算：1KB图片≈680tokens）
    def estimate_tokens(image_size_bytes: int) -> int:
        return int(image_size_bytes * 0.68)
    
    max_tokens_per_image = 3000  # Vision API单图限制
    target_bytes = int(max_tokens_per_image / 0.68)  # 约4.4KB
    
    with Image.open(image_path) as image:
        # 激进压缩策略
        aggressive_scales = [0.3, 0.4, 0.5, 0.6]
        aggressive_qualities = [25, 35, 45, 55]
        
        for scale in aggressive_scales:
            compressed = image.copy()
            new_size = (int(image.width * scale), int(image.height * scale))
            compressed = compressed.resize(new_size, Image.Resampling.LANCZOS)
            
            for quality in aggressive_qualities:
                buffer = io.BytesIO()
                compressed.save(buffer, format='JPEG', quality=quality)
                compressed_bytes = buffer.getvalue()
                
                estimated_tokens = estimate_tokens(len(compressed_bytes))
                if estimated_tokens <= max_tokens_per_image:
                    logger.info(f"自适应压缩成功: tokens={estimated_tokens}, size={len(compressed_bytes)}")
                    return _build_vision_format(compressed_bytes)
        
        # 最终回退：极限压缩
        tiny = image.resize((200, 150), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        tiny.save(buffer, format='JPEG', quality=20)
        return _build_vision_format(buffer.getvalue())
```

### 问题2：AI分析结果不稳定

**现象：** 相同的参考图片，AI分析出来的风格差异很大

**解决方案：** 分析结果一致性检查

```python
class AnalysisConsistencyChecker:
    """分析结果一致性检查器"""
    
    def __init__(self):
        self.reference_analyses = {}
        
    async def check_consistency(
        self, 
        template_id: str, 
        current_analysis: str,
        reference_images: List[str]
    ) -> dict:
        """检查分析结果一致性"""
        
        # 计算图片内容哈希作为参考key
        image_hash = self._calculate_images_hash(reference_images)
        
        consistency_score = 1.0
        issues = []
        
        # 与历史分析结果对比
        if image_hash in self.reference_analyses:
            reference = self.reference_analyses[image_hash]
            consistency_score = self._compare_analysis_similarity(
                current_analysis, reference["analysis"]
            )
            
            if consistency_score < 0.7:  # 一致性阈值
                issues.append("分析结果与历史记录差异较大")
        
        # 内容完整性检查
        completeness = self._check_analysis_completeness(current_analysis)
        if completeness < 0.8:
            issues.append("分析内容不够完整")
        
        # 保存本次分析作为参考
        self.reference_analyses[image_hash] = {
            "template_id": template_id,
            "analysis": current_analysis,
            "timestamp": time.time()
        }
        
        return {
            "consistency_score": consistency_score,
            "completeness_score": completeness,
            "overall_score": (consistency_score + completeness) / 2,
            "issues": issues,
            "passed": len(issues) == 0 and consistency_score > 0.7
        }
    
    def _compare_analysis_similarity(self, analysis1: str, analysis2: str) -> float:
        """比较两个分析结果的相似度"""
        
        # 提取关键信息进行比较
        colors1 = self._extract_colors(analysis1)
        colors2 = self._extract_colors(analysis2)
        
        fonts1 = self._extract_fonts(analysis1)  
        fonts2 = self._extract_fonts(analysis2)
        
        # 计算相似度
        color_similarity = len(set(colors1) & set(colors2)) / max(len(set(colors1) | set(colors2)), 1)
        font_similarity = len(set(fonts1) & set(fonts2)) / max(len(set(fonts1) | set(fonts2)), 1)
        
        return (color_similarity + font_similarity) / 2
```

### 问题3：分析任务超时处理

**现象：** 图片过多或过大时，AI分析超时失败

**解决方案：** 任务分片与超时重试

```python
async def _timeout_aware_analysis(
    self, 
    template_id: str, 
    image_paths: List[str],
    timeout_seconds: int = 300
) -> str:
    """带超时处理的分析任务"""
    
    try:
        # 使用asyncio.wait_for设置超时
        result = await asyncio.wait_for(
            self._execute_analysis(template_id, image_paths),
            timeout=timeout_seconds
        )
        return result
        
    except asyncio.TimeoutError:
        logger.warning(f"分析任务超时: template={template_id}, timeout={timeout_seconds}s")
        
        # 超时降级策略：减少图片数量重试
        if len(image_paths) > 3:
            logger.info("超时重试：减少参考图片数量")
            reduced_paths = image_paths[:3]  # 只取前3张
            return await self._timeout_aware_analysis(
                template_id, reduced_paths, timeout_seconds=180
            )
        
        # 最终回退：使用默认风格提示词
        return self._generate_fallback_style_prompt()
    
    except Exception as e:
        logger.error(f"分析任务异常: template={template_id}, error={e}")
        raise

def _generate_fallback_style_prompt(self) -> str:
    """生成回退用的默认风格提示词"""
    return """
# PPT模板风格提示词（默认商务风格）

## 整体设计理念
采用简洁商务风格，注重信息层级和视觉平衡。

## 配色方案
- **主色调**: #2563EB - 用于标题和重要元素
- **辅助色**: #3B82F6 - 用于次要标题和装饰
- **强调色**: #F59E0B - 用于高亮和按钮
- **背景色**: #FFFFFF
- **文字主色**: #1E293B
- **文字辅色**: #64748B

## 封面页设计
居中布局，大标题+副标题+简单装饰元素

## 正文页设计
左右分栏或上下结构，重点信息突出显示
"""
```

## 可复用经验

### 1. 多模态AI交互框架

**核心思想：** 统一接口处理文本+图片的AI分析任务

**适用场景：** 任何需要AI分析图片内容的应用

```python
class MultimodalAIFramework:
    def __init__(self, ai_service):
        self.ai_service = ai_service
        self.image_processors = []
        
    def add_image_processor(self, processor):
        """添加图片预处理器"""
        self.image_processors.append(processor)
    
    async def analyze_with_images(
        self, 
        text_prompt: str,
        image_paths: List[str],
        analysis_type: str = "general"
    ) -> str:
        """多模态分析统一接口"""
        
        # 预处理所有图片
        processed_images = []
        for path in image_paths:
            for processor in self.image_processors:
                path = await processor.process(path)
            processed_images.append(self._encode_for_vision(path))
        
        # 构建消息
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": text_prompt},
                *processed_images
            ]
        }]
        
        response = await self.ai_service.chat(messages)
        return response["content"]
```

### 2. 图片压缩通用策略

**适用场景：** 任何需要优化图片传输的场景

```python
class AdaptiveImageCompressor:
    def __init__(self, target_size: int = 72*1024):
        self.target_size = target_size
        self.compression_strategies = [
            self._jpeg_quality_compression,
            self._resize_compression, 
            self._format_conversion
        ]
    
    def compress(self, image_path: str) -> bytes:
        """自适应压缩图片"""
        with Image.open(image_path) as image:
            for strategy in self.compression_strategies:
                try:
                    compressed = strategy(image)
                    if len(compressed) <= self.target_size:
                        return compressed
                except Exception as e:
                    logger.warning(f"压缩策略失败: {strategy.__name__}, {e}")
        
        # 最终回退
        return self._fallback_compression(image)
```

### 3. 异步任务监控模式

**核心价值：** 长时间后台任务的状态跟踪和异常处理

```python
class AsyncTaskMonitor:
    def __init__(self):
        self.tasks = {}
        self.task_history = []
        
    def monitor_task(self, task_id: str, task: asyncio.Task):
        """监控异步任务"""
        self.tasks[task_id] = {
            "task": task,
            "start_time": time.time(),
            "status": "running"
        }
        
        # 设置完成回调
        task.add_done_callback(
            lambda t: self._on_task_done(task_id, t)
        )
    
    def _on_task_done(self, task_id: str, task: asyncio.Task):
        task_info = self.tasks.pop(task_id, {})
        duration = time.time() - task_info.get("start_time", 0)
        
        result = {
            "task_id": task_id,
            "duration": duration,
            "success": not task.exception(),
            "error": str(task.exception()) if task.exception() else None
        }
        
        self.task_history.append(result)
        
        # 保留最近100条记录
        if len(self.task_history) > 100:
            self.task_history = self.task_history[-100:]
```

## 适用场景

### 完全适用的场景

1. **AI驱动的设计分析**
   - 网页设计风格提取
   - UI组件库自动分类
   - 品牌视觉识别系统

2. **多媒体内容处理**
   - 图片批量分析和标记
   - 视频缩略图风格统一
   - 设计素材自动分类

3. **模板化内容生成**
   - 文档模板系统
   - 邮件模板生成
   - 证书批量制作

### 需要调整的场景

1. **实时性要求高的场景**：需要预分析缓存
2. **资源受限环境**：简化压缩策略，降低质量要求
3. **隐私敏感场景**：需要本地AI模型，避免上传到云端

### 扩展建议

1. **风格迁移**：支持将一个模板的风格应用到另一个内容
2. **智能推荐**：基于用户历史偏好推荐模板
3. **协同编辑**：支持团队共享和编辑模板库
