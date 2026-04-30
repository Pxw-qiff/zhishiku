---
title: Cloudflare Tunnel Windows版使用指南
category: 运维部署
direction: 内网穿透
tags:
  - Cloudflare Tunnel
  - cloudflared
  - 内网穿透
  - HTTPS隧道
related:
  - type: 互补方案
    doc: 运维部署/Nginx/nginx-域名反代与SSL证书指南
    note: Nginx处理传统反代+SSL，Cloudflare Tunnel实现零公网IP的内网穿透，两者互补
capabilities:
  - 临时内网穿透（一行命令暴露本地服务）
  - 长期隧道绑定自定义域名
created: 2026-04-25
complexity: ⭐⭐
---

# Cloudflare Tunnel Windows版使用指南

> 使用 Cloudflare Tunnel（cloudflared）将本地服务通过 HTTPS 安全暴露到公网，无需公网IP和端口映射。

## 环境准备

1. **下载 cloudflared**：[cloudflared-windows-amd64.exe](https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe)
2. 将下载的文件重命名为 `cloudflared.exe`，放入系统 PATH 或工作目录

## 临时穿透（用完即关）

无需登录，一行命令生成随机 HTTPS 公网地址：

```bash
cloudflared.exe tunnel --url http://localhost:8080
```

- 自动生成一个 `https://xxx.trycloudflare.com` 随机地址
- 关闭终端即断开，适合临时调试/演示

## 长期隧道（绑定自定义域名）

### 1. 登录授权（仅首次）

```bash
cloudflared.exe login
```

浏览器弹出 Cloudflare 授权页面，选择要绑定的域名完成授权。

### 2. 创建隧道

```bash
cloudflared.exe tunnel create mytunnel
```

创建名为 `mytunnel` 的专属隧道，生成固定隧道 ID。

### 3. 绑定域名

```bash
cloudflared.exe tunnel route dns mytunnel test.yourdomain.com
```

将隧道绑定到自定义域名（域名须已托管在 Cloudflare）。

### 4. 启动隧道

```bash
# 使用默认配置启动
cloudflared.exe tunnel run mytunnel

# 指定本地端口启动
cloudflared.exe tunnel run --url http://localhost:5001 mytunnel
```

启动后通过 `https://test.yourdomain.com` 即可访问本地 5001 端口服务。

## 关键注意事项

1. **Windows 必须带 `.exe` 后缀**：所有 cloudflared 命令必须写 `cloudflared.exe`，省略会提示"命令未识别"
2. **登录前提**：长期穿透（创建/绑定/启动隧道）必须先完成 `login` 授权；临时穿透可跳过
3. **域名托管**：绑定自定义域名前，域名的 DNS 须已托管在 Cloudflare

## 常用命令速查

| 场景 | 命令 |
|------|------|
| 临时穿透 | `cloudflared.exe tunnel --url http://localhost:端口` |
| 登录授权 | `cloudflared.exe login` |
| 创建隧道 | `cloudflared.exe tunnel create 隧道名` |
| 绑定域名 | `cloudflared.exe tunnel route dns 隧道名 域名` |
| 启动隧道 | `cloudflared.exe tunnel run --url http://localhost:端口 隧道名` |
