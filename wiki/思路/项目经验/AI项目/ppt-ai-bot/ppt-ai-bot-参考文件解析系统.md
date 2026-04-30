---
title: 多格式参考文件上传解析系统
category: 项目经验
direction: AI项目
project: PPT-AI-Bot
tags:
  - 文件解析
  - PDF提取
  - Vision API
  - 文件安全
  - 路径穿越防护
  - OLE2
  - 魔数校验
scenes:
  - PPT-AI-Bot让用户上传Word/PDF/图片作为PPT内容参考，AI生成时融入文件内容
  - 任何需要用户上传文档的AI产品都需要解析内容并投喂给模型
  - 产品经理说：用户上传了文件，AI生成的PPT要包含文件里的内容
pitfalls:
  - 扫描版PDF提取文本为空误以为文件损坏
  - 旧版.doc格式直接用python-docx打开报错
  - 路径穿越攻击（../../../etc/passwd）
  - 假扩展名攻击（.exe重命名为.jpg上传）
  - 超长内容导致AI Context溢出
created: 2026-04-10
complexity: ⭐⭐⭐
capabilities:
  - PPT-AI-Bot让用户上传Word/PDF/图片作为PP
  - 任何需要用户上传文档的AI产品都需要解析内容并投喂给模型
---

# 多格式参考文件上传解析系统

> PPT-AI-Bot 的参考文件解析方案：支持 txt/md/pdf/doc/docx/png/jpg 等 10 种格式，文件魔数校验防假扩展名，PDF 空内容智能检测（识别扫描版），旧版 .doc 双阶段降级解析，图片通过 Vision API 提取内容，路径穿越防护，内容截断保护，完整处理从上传到 AI 可用文本的全链路。

---

## 业务背景

PPT-AI-Bot 允许用户上传参考文件辅助 AI 生成 PPT：

- 用户有一份市场调研报告（Word/PDF），希望 AI 基于这份报告生成 PPT
- 用户有一张图表截图，希望 AI 提取图表数据融入 PPT
- 用户有一份 txt 大纲，直接用大纲内容生成

文件解析需要满足：
1. **多格式支持**：办公场景常见的文档和图片格式都要能处理
2. **内容准确提取**：不能乱码，表格内容也要提取
3. **安全防护**：防止恶意文件攻击服务器
4. **友好错误提示**：用户上传的扫描版 PDF 无法提取时，要给明确提示而非 500 错误

---

## 支持的格式与解析方案

| 格式 | 解析方式 | 关键约束 |
|-----|---------|---------|
| `.txt` / `.md` | 多编码尝试解码 | utf-8→gbk→gb2312→latin-1 |
| `.pdf` | pypdf 提取文本 | 扫描版PDF返回友好错误 |
| `.docx` | python-docx 段落+表格 | 表格内容也会提取 |
| `.doc` | 先尝试 docx，失败再 OLE2 | 旧版二进制格式 |
| 图片（6种） | AI Vision API 描述提取 | 异步调用，消耗 Token |

---

## 安全防护设计

### 1. 文件扩展名白名单

```python
REFERENCE_ALLOWED_EXT = {
    ".txt", ".md", ".pdf", ".doc", ".docx",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"
}

ext = os.path.splitext(file.filename or "")[1].lower()
if ext not in REFERENCE_ALLOWED_EXT:
    raise HTTPException(400, f"不支持的文件类型: {ext}")
```

### 2. 文件魔数校验（防假扩展名）

扩展名可以伪造（把 .exe 改名为 .jpg 上传），但文件头魔数不会变。

```python
# file_validator.py
MAGIC_BYTES = {
    ".jpg":  [(b"\xff\xd8\xff", 0)],
    ".png":  [(b"\x89PNG\r\n\x1a\n", 0)],
    ".pdf":  [(b"%PDF", 0)],
    ".docx": [(b"PK\x03\x04", 0)],   # ZIP格式
    ".doc":  [(b"\xd0\xcf\x11\xe0", 0)],  # OLE2格式
    # ...
}

def validate_file_magic(content: bytes, ext: str) -> bool:
    """校验文件头魔数是否与扩展名匹配"""
    if ext not in MAGIC_BYTES:
        return True   # 无魔数定义的格式放行（txt等文本文件）
    for magic, offset in MAGIC_BYTES[ext]:
        if content[offset:offset+len(magic)] == magic:
            return True
    return False
```

### 3. 路径穿越防护

```python
# 访问已上传文件的端点（图片预览）
file_path = os.path.join(REFERENCE_UPLOAD_DIR, filename)
real_path = os.path.realpath(file_path)    # 解析所有符号链接和 ..
real_dir  = os.path.realpath(REFERENCE_UPLOAD_DIR)

if not real_path.startswith(real_dir):
    raise HTTPException(403, "非法路径")  # 拒绝 ../../etc/passwd 类攻击
```

### 4. 文件大小限制

```python
max_size = settings.MAX_FILE_SIZE_MB * 1024 * 1024
if len(content) > max_size:
    raise HTTPException(400, f"文件大小超限，最大{settings.MAX_FILE_SIZE_MB}MB")
```

---

## 各格式解析实现

### TXT/MD：多编码尝试

```python
def parse_txt(content: bytes) -> str:
    for encoding in ("utf-8", "gbk", "gb2312", "latin-1"):
        try:
            return content.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return content.decode("utf-8", errors="replace")  # 最终兜底
```

国内文档常见 GBK 编码，直接用 UTF-8 解码会乱码，需要按顺序尝试。

### PDF：提取文本 + 扫描版检测

```python
def parse_pdf(content: bytes) -> str:
    reader = PdfReader(io.BytesIO(content))
    texts = []
    for page in reader.pages:
        text = page.extract_text()
        if text:
            texts.append(text.strip())
    result = "\n\n".join(texts)

    # 扫描版PDF：有页数但提取不到文本 → 友好提示
    if not result.strip():
        raise ValueError(
            f"PDF共{len(reader.pages)}页但未提取到文本内容，"
            "可能是扫描版PDF，请尝试上传截图或转换为可选择文本的PDF"
        )
    return result
```

**设计决策**：不静默返回空字符串，而是主动报错并给出明确的解决方向。用户知道问题在哪，体验远好于"文件解析成功但AI不知道内容"。

### DOCX：段落 + 表格

```python
def parse_docx(content: bytes) -> str:
    doc = Document(io.BytesIO(content))
    texts = []

    # 提取段落
    for para in doc.paragraphs:
        if para.text.strip():
            texts.append(para.text.strip())

    # 提取表格（用 | 分隔列，模拟表格结构）
    for table in doc.tables:
        for row in table.rows:
            row_text = " | ".join(
                cell.text.strip() for cell in row.cells if cell.text.strip()
            )
            if row_text:
                texts.append(row_text)

    return "\n".join(texts)
```

### 旧版 .doc：两阶段降级解析

```python
def parse_doc(content: bytes) -> str:
    # 策略1：尝试用 python-docx 打开
    # （部分 .doc 文件实际是 docx 格式，只是扩展名是 .doc）
    try:
        return parse_docx(content)
    except Exception:
        pass

    # 策略2：OLE2 二进制提取
    # OLE2 格式中文本通常以 UTF-16LE 存储
    try:
        try:
            decoded = content.decode("utf-16-le", errors="ignore")
        except Exception:
            decoded = content.decode("latin-1", errors="ignore")

        # 提取连续可读字符片段（中文+英文+数字+标点，长度≥4）
        chunks = re.findall(
            r'[\u4e00-\u9fff\u3000-\u303fA-Za-z0-9\s,.!?，。！？、；：""\-()\[\]]{4,}',
            decoded
        )
        result = "\n".join(chunk.strip() for chunk in chunks if chunk.strip())
        if result and len(result) > 20:
            return result
    except Exception as e:
        logger.warning(f"DOC二进制提取失败: {e}")

    raise ValueError(".doc 旧版格式解析失败，请将文件另存为 .docx 格式后重新上传")
```

**为什么需要两阶段**：很多"假 .doc"文件实际上是用 Word 另存为 docx 后手动改扩展名的，直接用 docx 解析能成功；真正的旧版 .doc（Word 97-2003 二进制格式）才需要 OLE2 解析。

### 图片：Vision API 提取

```python
async def parse_image(content: bytes, filename: str) -> str:
    """用AI Vision API提取图片中的文字、图表、数据"""
    ext = os.path.splitext(filename)[1].lower().lstrip(".")
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", ...}.get(ext, "image/png")

    img_b64 = base64.b64encode(content).decode("utf-8")
    ai_service = AIModelService()
    messages = [
        {"role": "system", "content": "你是专业的图片内容分析助手。请提取图片中的所有文字、图表数据、结构信息。输出纯文本，不要使用markdown格式。"},
        {"role": "user", "content": [
            {"type": "text", "text": "请提取并描述这张图片中的所有内容，包括文字、数据、图表等信息。"},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{img_b64}"}},
        ]},
    ]
    result = await ai_service.chat(messages=messages)
    return result.get("content", "")
```

---

## 上传接口完整流程

```
POST /projects/{project_id}/upload-reference

1. 校验项目归属（用户只能上传到自己的项目）
2. 扩展名白名单检查
3. 读取文件内容（内存）
4. 文件大小检查
5. 文件魔数校验（validate_file_magic）
6. 解析文件内容（parse_file → 异步，支持图片Vision）
7. 空内容检查（解析结果为空 → 报错）
8. 内容截断（超 50000 字符 → 截断并加提示）
9. 保存原始文件到磁盘（uploads/references/{file_id}{ext}）
10. 构造 file_info 并追加到 project.reference_files（JSON列表）
11. flag_modified + commit
12. 返回 { id, filename, type, size, content_length }
```

### 内容截断保护

```python
max_content_chars = 50000
if len(parsed_text) > max_content_chars:
    parsed_text = (
        parsed_text[:max_content_chars]
        + f"\n\n... (内容过长，已截断至{max_content_chars}字符)"
    )
```

原因：超长内容会超出 AI 的 Context Window（GPT-4 约 128K tokens），且单个参考文件占用太多 token 会挤压生成内容的空间。5万字符 ≈ 3-4万 tokens，已经足够。

---

## 遇到的问题与解决过程

### 问题1：用户上传扫描版 PDF，AI 什么也没学到

**场景**：用户上传了一份扫描的合同 PDF，解析成功但 `parsed_text` 是空字符串，AI 生成的 PPT 完全没有参考文件的内容，用户以为是 Bug。

**根因**：扫描版 PDF 本质是图片，pypdf 提取不到文本，但之前代码默默返回空字符串。

**解决**：在 pypdf 提取后检查是否为空，是则抛出明确错误：
```
"PDF共5页但未提取到文本内容，可能是扫描版PDF，请尝试上传截图或转换为可选择文本的PDF"
```

### 问题2：旧版 .doc 文件解析报 BadZipFile

**场景**：用户上传了 Word 97 格式的 .doc 文件，python-docx 报 `BadZipFile`（因为 docx 是 zip 格式，而旧版 doc 不是）。

**根因**：python-docx 只支持 docx 格式，对旧版 .doc 无能为力，而且报的是 zip 相关的错误，用户完全看不懂。

**解决**：先用 docx 解析失败后降级到 OLE2 二进制文本提取，最终无法解析时给出明确指导（"请另存为 .docx"）。

### 问题3：中文文档 GBK 编码解码乱码

**场景**：用户上传了旧版 Windows 创建的 txt 文件，GBK 编码，直接 utf-8 decode 报错。

**解决**：按 utf-8→gbk→gb2312→latin-1 顺序尝试，最终 latin-1 是字节级 1:1 映射，任何文件都能成功 decode（虽然中文会乱码，但不会崩溃，latin-1 作为最终兜底）。

---

## 可复用经验

1. **魔数校验是文件上传的标配**：扩展名由用户控制，魔数由文件格式决定，两者都要检查。防止攻击者上传可执行文件或利用 imagemagick 等工具解析漏洞。

2. **旧版 .doc 用两阶段降级**：很多"doc"文件其实是假的，先 docx 解析再 OLE2，可以覆盖 90% 的 doc 文件。无法解析时必须给出明确操作指引（另存为 docx），而非神秘报错。

3. **扫描版 PDF 要主动识别并友好提示**：`pypdf.extract_text()` 返回空字符串时，不要静默处理，要告知用户是扫描版问题及解决方法。

4. **路径穿越防护用 realpath 比较**：不要自己解析 `../`，用 `os.path.realpath` 解析后比较前缀，这是防路径穿越的标准做法，能防御符号链接攻击。

5. **内容截断加提示比静默截断更好**：`"...(内容过长，已截断至50000字符)"` 让用户和 AI 都知道内容被截断了，避免 AI 以为已经看到全部内容。

6. **图片 Vision 解析是异步的**：图片需要调用 AI API，而文档解析是同步的。`parse_file` 是 async 函数，内部对文档调同步解析函数，对图片调异步 AI API，统一了调用方式。

---

## 适用场景

- 任何需要用户上传文档/图片并提取内容的 AI 产品
- 需要处理中国用户常见文档格式（旧版 doc、GBK 编码 txt）的系统
- 有安全要求的文件上传接口（防伪造、防路径穿越）
