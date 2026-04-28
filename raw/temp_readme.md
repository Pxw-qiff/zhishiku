# Claude Desktop 简体中文语言包

将 Claude Desktop 桌面客户端的界面语言汉化为简体中文。

## 原理

Claude Desktop 是基于 Electron 的应用，使用 JSON 文件存储界面翻译。应用启动时会根据系统语言偏好加载对应的 `xx-XX.json` 翻译文件。官方已内置日语、韩语、法语等多种语言，但尚未提供简体中文。

本项目通过在 `resources` 目录下添加 `zh-CN.json` 翻译文件实现汉化，**无需修改任何原有文件**。

## 安装方法

### 方法一：运行安装脚本（推荐）

**Windows 用户：**
```bash
# 双击 install.bat
# 或在命令行中运行：
python install.py
```

**macOS/Linux 用户：**
```bash
python3 install.py
```

> 如果安装到 Windows Store 版本，可能需要管理员权限。

### 方法二：手动安装

1. 找到 Claude Desktop 的 `resources` 目录：
   - **Windows Store 版**: `C:\Program Files\WindowsApps\Claude_xxx\app\resources\`
   - **Windows 安装版**: `%LOCALAPPDATA%\Programs\claude-desktop\resources\`
   - **macOS**: `/Applications/Claude.app/Contents/Resources/`

2. 将 `zh-CN.json` 复制到该目录

3. 重启 Claude Desktop

### 安装后

确保系统语言设置为**简体中文**，或在 Claude Desktop 设置中手动切换语言。重启应用后生效。

## 卸载

```bash
python install.py --uninstall
```

或手动删除 `resources` 目录下的 `zh-CN.json` 文件。

## 命令行选项

| 参数 | 说明 |
|------|------|
| `--uninstall` | 卸载中文语言包 |
| `--path <路径>` | 手动指定 resources 目录路径 |
| `--no-backup` | 安装时不备份原有文件 |
| `--validate` | 仅验证翻译完整性，不安装 |

## 翻译覆盖

当前翻译覆盖了 Claude Desktop 的所有 278 个界面字符串，包括：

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

## 注意事项

- Windows Store 版本的 `WindowsApps` 目录受系统保护，需要管理员权限写入
- 每次 Claude Desktop 大版本更新后可能需要重新安装
- 此项目仅翻译原生菜单和对话框，网页端 UI 内容由服务器控制

## 参与贡献

欢迎提交 PR 改进翻译质量！编辑 `zh-CN.json` 即可，键名为内容哈希，对应的英文原文见 `en-US.json`。

## 许可证

MIT License
