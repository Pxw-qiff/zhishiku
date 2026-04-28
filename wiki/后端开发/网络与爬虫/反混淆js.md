# JS 反混淆工具使用指南

**摘要**：适用于 obfuscator.io 生成的混淆代码，基于 Babel AST，支持现代 JS 语法（class fields 等）。
**标签**：#逆向 #JS反混淆 #Babel-AST #deobfuscator
**创建日期**：2026-04-08

---

# JS 反混淆工具使用指南

## 1. obfuscator-io-deobfuscator

适用于 obfuscator.io 生成的混淆代码，基于 Babel AST，支持现代 JS 语法（class fields 等）。

### 安装

```bash
git clone https://github.com/ben-sb/obfuscator-io-deobfuscator.git
cd obfuscator-io-deobfuscator
npm install
```

### 使用方法

```bash
# 基本用法：指定输入文件，输出默认为 deobfuscated.js
node dist/cli.js <input_path>

# 指定输出路径
node dist/cli.js <input_path> -o <output_path>

# 示例
node dist/cli.js D:\project\fenxi\extension\dist\extension3.js -o D:\project\fenxi\extension\dist\output.js

# 静默模式（不输出到控制台）
node dist/cli.js <input_path> -o <output_path> -s
```

### 参数说明

| 参数 | 说明 |
|------|------|
| `input_path` | 要反混淆的 JS 文件路径（位置参数，无需 -i） |
| `-o, --output` | 输出文件路径，默认 `deobfuscated.js` |
| `-s, --silent` | 静默模式，不向 stdout 输出内容 |
| `-V, --version` | 查看版本号 |
| `-h, --help` | 查看帮助 |

---

## 2. js-deobfuscator（kuizuo）

基于 Babel AST 的自动化 JS 反混淆工具，支持在线 Playground、CLI 和编程 API。

### 安装

```bash
# 全局安装
npm install -g js-deobfuscator

# 项目内安装
npm install js-deobfuscator
```

### 使用方法

```bash
# 基本用法
js-deobfuscator -i <input.js> -o <output.js>

# 如果是 ES Module 格式，加 -m 参数
js-deobfuscator -i <input.js> -o <output.js> -m

# 使用 npx（无需全局安装）
npx js-deobfuscator -i <input.js> -o <output.js>
```

### 参数说明

| 参数 | 说明 |
|------|------|
| `-i, --input` | 输入文件路径，默认 `input/source.js` |
| `-o, --output` | 输出文件路径，默认 `output/output.js` |
| `-m, --module` | 解析为 ES Module |
| `-h, --help` | 查看帮助 |

### 注意事项

- 该工具底层使用 shift-parser，**不支持 class fields 等较新的 JS 语法**
- 如果报错 `Only methods are allowed in classes`，说明目标文件使用了 class 字段属性语法，应改用 obfuscator-io-deobfuscator

---

## 3. 工具选择建议

| 场景                    | 推荐工具                          |     |
| --------------------- | ----------------------------- | --- |
| obfuscator.io 混淆的代码   | obfuscator-io-deobfuscator    |     |
| 包含 class fields 等现代语法 | obfuscator-io-deobfuscator    |     |
| 一般字符串加密/数组旋转混淆        | js-deobfuscator               |     |
| 快速在线测试                | js-deobfuscator 在线 Playground |     |

**优先尝试 obfuscator-io-deobfuscator**，它的 Babel 解析器兼容性更好。

---

## 4. 常见问题

### Q: npm install -g @kuizuo/deobfuscator 报 404
A: 包名错误，正确的包名是 `js-deobfuscator`，不是 `@kuizuo/deobfuscator`。

### Q: js-deobfuscator 报错 `Only methods are allowed in classes`
A: shift-parser 不支持 class fields 语法，改用 obfuscator-io-deobfuscator。

### Q: js-deobfuscator -i 没生效，仍然找 input/source.js
A: 尝试用等号赋值方式：`js-deobfuscator -i=extension.js -o=output.js`

### Q: obfuscator-io-deobfuscator 报 unknown option '-i'
A: 该工具的输入文件是位置参数，不需要 -i 标志。正确用法：`node dist/cli.js <input.js> -o <output.js>`

## 相关页面

