# Claude Desktop 简体中文语言包

**摘要**：通过向 Electron 应用的 resources 目录注入 zh-CN.json 翻译文件，将 Claude Desktop 桌面客户端界面汉化为简体中文，无需修改任何原有文件。
**标签**：#Claude #桌面应用 #汉化 #Electron #国际化
**创建日期**：2026-04-28
**来源**：https://github.com/wangshicheng-wsc/claude-desktop-zh-cn

---

## 概述

Claude Desktop 基于 Electron 构建，使用 JSON 文件存储界面翻译，启动时根据系统语言偏好加载对应的 `xx-XX.json` 文件。官方已内置日语、韩语、法语等多种语言，但尚未提供简体中文。

本项目通过在 `resources` 目录下添加 `zh-CN.json` 实现汉化，**不修改任何原有文件**，卸载只需删除该文件。

## 安装

### 脚本安装（推荐）

```bash
# Windows：双击 install.bat 或命令行
python install.py

# macOS/Linux
python3 install.py
```

> Windows Store 版本可能需要管理员权限。

### 手动安装

将 `zh-CN.json` 复制到 Claude Desktop 的 `resources` 目录：

| 平台 | 路径 |
|------|------|
| Windows Store 版 | `C:\Program Files\WindowsApps\Claude_xxx\app\resources\` |
| Windows 安装版 | `%LOCALAPPDATA%\Programs\claude-desktop\resources\` |
| macOS | `/Applications/Claude.app/Contents/Resources/` |

安装后确保系统语言设置为简体中文，或在 Claude Desktop 设置中手动切换，重启生效。

## CLI 选项

| 参数 | 说明 |
|------|------|
| `--uninstall` | 卸载中文语言包 |
| `--path <路径>` | 手动指定 resources 目录路径 |
| `--no-backup` | 安装时不备份原有文件 |
| `--validate` | 仅验证翻译完整性，不安装 |

## 翻译覆盖范围

覆盖全部 278 个界面字符串：

- 菜单栏（文件、编辑、视图、窗口、帮助）
- 对话框和提示信息
- 更新、设置、扩展管理
- MCP 配置相关
- Cowork 虚拟机相关
- 错误信息和状态提示

## 兼容性

- 基于 Claude Desktop Windows Store 版 v1.569.0 提取
- 翻译键基于内容哈希，跨版本通常兼容
- 新版本可能新增翻译键，未覆盖的键会显示英文原文
- 每次大版本更新后可能需要重新安装

## 注意事项

- Windows Store 版的 `WindowsApps` 目录受系统保护，需管理员权限写入
- 此项目仅翻译原生菜单和对话框，网页端 UI 内容由服务器控制

## 同类项目对比

| 项目 | 方式 | 范围 |
|------|------|------|
| **claude-desktop-zh-cn**（本页） | 语言包注入，不修改原文件 | 278 个原生 UI 字符串 |
| **claude-desktop-cn**（Qiao-920） | 完整中文分支，二次开发 | 全界面 + Code 工作区、MCP、Skills、Project 等扩展功能 |

## 相关页面

- [[claude-mem]] — Claude Code 跨会话持久化记忆系统
