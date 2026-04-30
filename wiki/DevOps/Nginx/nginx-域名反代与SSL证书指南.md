---
title: Nginx 域名反向代理 + SSL 证书自动续期决策指南
category: 运维部署
direction: Nginx
tags:
  - Nginx
  - 反向代理
  - SSL
  - acme.sh
  - HTTPS
  - 自动续期
pitfalls:
  - DNS未解析导致访问无响应
  - 防火墙未放行80/443端口
  - Docker环境443端口未映射
  - acme.sh HTTP验证路径不可达
  - 证书域名与server_name不匹配
  - reloadcmd与部署方式不匹配
capabilities:
  - Nginx多环境探测与自适应配置
  - SSL证书申请与自动续期
  - 多域名独立配置互不干扰
  - HTTP到HTTPS自动跳转
related:
  - type: 互补方案
    doc: 运维部署/Docker/docker-compose-全栈部署实践
    note: 本文侧重Nginx域名+SSL独立配置，对方侧重Docker Compose编排中的Nginx容器化部署
  - type: 互补方案
    doc: 运维部署/内网穿透/cloudflared-tunnel-windows使用指南
    note: Nginx处理传统反代+SSL，Cloudflare Tunnel实现零公网IP的内网穿透，两者互补
created: 2026-04-13
complexity: ⭐⭐
---

# Nginx 域名反向代理 + SSL 证书自动续期 — AI 操作决策指南

> **文档定位**：这是一份面向 AI 助手的**决策流程指南**，不是写死的教程。
> AI 应根据此流程自主探测环境、做出判断、动态生成命令，而不是复制粘贴。
> 支持同一台服务器配置**多个域名 + 多个项目**的场景。

---

## 前置条件：必须从用户处获取的信息

在执行任何操作前，**必须逐项确认**：

1. **域名**：用户要绑定的域名（追问是否需要 www 子域）
2. **项目端口**：后端服务在本机监听的端口号
3. **DNS 解析确认**：用户是否已将域名 A 记录指向本服务器公网 IP

> 如果用户尚未完成 DNS 解析 → **立即暂停**，要求用户先去域名服务商处添加 A 记录，等解析生效后再继续。
> 如果用户要一次性配置多个域名，让用户列出所有「域名 → 端口」的对应关系，逐个处理。

---

## 阶段一：环境探测

**目标**：搞清楚 Nginx 在哪、怎么管理、配置文件放哪。

### 1.1 判断 Nginx 部署方式

按顺序探测，命中即停：

1. 检查 `/www/server/panel` 是否存在 → **宝塔面板**
2. 检查 `docker ps` 中是否有 nginx 容器 → **Docker 部署**
3. 检查 `command -v nginx` 或 `/usr/sbin/nginx` → **直装 Nginx**
4. 都没有 → **未安装**，需先指导安装

### 1.2 定位关键路径

无论哪种部署方式，AI 需要自行探测并确定以下信息（不要假设，必须通过命令确认）：

- **站点配置目录**：新的 `.conf` 文件应该放在哪里
- **主配置是否 include 了该目录**：确认新配置能被加载
- **Nginx 重载命令**：不同环境重载方式不同
- **SSL 证书应存放的目录**：需要在宿主机可访问的路径
- **443 端口是否可用**：Docker 环境需确认端口映射

#### 探测思路（不是固定命令，AI 自行组合）

- 宝塔：查看 `/www/server/panel/vhost/nginx/` 下已有的 `.conf` 文件学习命名规则和配置风格
- Docker：用 `docker inspect` 查看挂载卷，找到宿主机上的配置目录和 SSL 目录；检查是否映射了 443 端口
- 直装：用 `nginx -V` 查看编译参数，用 `grep include` 查主配置中加载了哪些目录

#### 多域名场景特别注意

- 查看配置目录下是否**已有其他站点配置**，了解现有命名规范和目录结构
- 新增配置**不能影响已有站点**，每个域名一个独立的 `.conf` 文件
- SSL 证书按域名区分存放（如 `ssl/域名.pem`、`ssl/域名.key`）

---

## 阶段二：配置 HTTP 反向代理

**目标**：先让域名通过 HTTP 能访问到项目，同时为后续证书申请预留验证路径。

### AI 应做的事

1. 在探测到的配置目录下，**新建一个以域名命名的 `.conf` 文件**
2. 配置内容包含：
   - `listen 80`
   - `server_name` 填用户的域名
   - `location ^~ /.well-known/acme-challenge/` 指向一个 webroot 目录（需创建）
   - `location /` 反向代理到 `127.0.0.1:用户端口`
   - proxy_set_header 系列（Host、X-Real-IP、X-Forwarded-For、X-Forwarded-Proto、Upgrade、Connection）
   - 合理的超时设置（SSE/流式场景建议 300s）
3. 创建 webroot 验证目录
4. 测试配置语法 → 重载 Nginx
5. 用 `curl -I http://域名` 验证是否可访问

### 失败排查方向

- 防火墙是否放行 80 端口
- 项目服务是否在运行（curl 本地端口测试）
- DNS 是否生效（ping 域名）
- 配置文件是否被主配置 include

---

## 阶段三：申请并安装 SSL 证书

**目标**：使用 acme.sh 申请免费证书，安装到 Nginx，配置自动续期。

### 3.1 安装 acme.sh

检查 `~/.acme.sh/acme.sh` 是否已存在，不存在则安装。安装后设置默认 CA 为 Let's Encrypt。

> 如果服务器上已经通过 acme.sh 管理了其他域名的证书，**不要重复安装**，直接复用。

### 3.2 申请证书

**优先使用 HTTP Webroot 验证**（阶段二已预留了验证路径），这是最简单的方式。

如果 HTTP 验证失败，再考虑 DNS API 验证（需要向用户索取 DNS 服务商的 API Key）。

> 多域名场景：每个域名独立申请证书，不要把不相关的域名放在一张证书里。

### 3.3 安装证书

将证书文件安装到 SSL 目录，文件按域名命名。

**关键**：`--reloadcmd` 必须与实际环境匹配：
- 直装/宝塔 → `nginx -s reload` 或 `systemctl reload nginx`
- Docker → `docker restart 容器名` 或 `docker exec 容器名 nginx -s reload`

---

## 阶段四：启用 HTTPS

**目标**：更新 Nginx 配置，启用 SSL，HTTP 自动跳转 HTTPS。

### AI 应做的事

1. **修改**阶段二创建的 `.conf` 文件（不是新建），改为：
   - 80 端口 server 块：保留 acme 验证路径，其余请求 `return 301 https://...`
   - 新增 443 端口 server 块：配置 ssl_certificate/ssl_certificate_key 指向证书文件，反向代理配置与之前一致
   - SSL 安全参数：TLSv1.2+、合理的 cipher suite、session cache
2. 测试配置语法 → 重载 Nginx
3. 验证 HTTPS 可访问

### 多域名场景

- 每个域名的 `.conf` 文件独立修改，互不影响
- 如果多个域名共用 443 端口，Nginx 通过 SNI（server_name）自动区分

---

## 阶段五：最终验证（必须执行）

所有配置完成后，**按顺序执行以下验证**：

### 5.1 DNS 验证

获取服务器公网 IP，与域名解析 IP 对比，确认一致。

### 5.2 访问链路验证

- HTTP 请求应返回 301 跳转到 HTTPS
- HTTPS 请求应返回 200
- SSL 证书域名和有效期正确

### 5.3 自动续期验证

确认 crontab 中存在 acme.sh 的定时任务。可选执行 `--dry-run` 测试续期流程。

### 5.4 多域名额外验证

如果配置了多个域名，**每个域名都要独立验证上述三项**，确保互不干扰。

---

## 故障排查决策树

```
访问域名无响应
├── ping 域名不通 → DNS 未解析或未生效，让用户检查
├── ping 通但 curl 超时 → 检查防火墙（80/443 端口）
├── curl 返回连接拒绝 → Nginx 未启动或未监听该端口
└── curl 返回 502/504 → 后端项目未运行或端口不对

证书申请失败
├── HTTP 验证失败 → 检查 .well-known 路径是否可从外网访问
├── DNS 验证失败 → API Key 不正确或 DNS 服务商不匹配
└── 频率限制 → Let's Encrypt 有速率限制，等待后重试或换域名测试

HTTPS 证书错误
├── 证书域名不匹配 → 检查申请时的 -d 参数
├── 证书过期 → 手动执行续期
└── 证书文件路径错误 → 检查 Nginx 配置中的路径与实际文件是否一致
```

---

## 执行清单（AI 逐项推进，每步确认后再下一步）

- [ ] 收集用户信息（域名、端口、确认 DNS）
- [ ] 探测 Nginx 部署方式和关键路径
- [ ] 查看已有站点配置（避免冲突）
- [ ] 创建 HTTP 反向代理配置 → 验证可访问
- [ ] 安装/检查 acme.sh
- [ ] 申请 SSL 证书
- [ ] 安装证书到指定目录
- [ ] 更新配置启用 HTTPS → 验证可访问
- [ ] DNS 解析验证
- [ ] 自动续期验证
- [ ] （多域名）对每个域名重复上述流程
