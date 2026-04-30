---
title: Docker Compose全栈项目部署实践
category: 运维部署
direction: Docker
tags:
  - Docker Compose
  - 全栈部署
  - PostgreSQL
  - Nginx
related:
  - type: 互补方案
    doc: 运维部署/Nginx/nginx-域名反代与SSL证书指南
    note: 本文侧重Docker Compose编排中的Nginx容器化部署，对方侧重Nginx域名+SSL独立配置
created: 2026-04-09
complexity: ⭐⭐
---

# Docker Compose全栈项目部署实践

> 来源项目：PPT-AI-Bot — FastAPI + React + PostgreSQL + Redis 的Docker Compose编排部署

---

## 一、服务编排架构

```yaml
services:
  postgres:        # 数据库
  redis:           # 缓存/限流/Token黑名单
  backend:         # FastAPI后端
  frontend:        # React前端(Nginx托管)
```

### 服务依赖关系

```
frontend → backend → postgres + redis
```

---

## 二、各服务配置要点

### 2.1 PostgreSQL

```yaml
postgres:
  image: postgres:15
  environment:
    POSTGRES_USER: postgres
    POSTGRES_PASSWORD: postgres
    POSTGRES_DB: ppt_ai_bot
  volumes:
    - pgdata:/var/lib/postgresql/data    # 数据持久化
  ports:
    - "5432:5432"
  healthcheck:
    test: ["CMD-SHELL", "pg_isready -U postgres"]
    interval: 10s
    timeout: 5s
    retries: 5
```

**关键点：**
- `volumes` 持久化数据，容器重建不丢数据
- `healthcheck` 让依赖方等待数据库就绪

### 2.2 Redis

```yaml
redis:
  image: redis:7-alpine
  ports:
    - "6379:6379"
  command: redis-server --appendonly yes    # AOF持久化
```

### 2.3 后端（FastAPI）

```yaml
backend:
  build: ./backend
  ports:
    - "4199:4199"
  environment:
    DATABASE_URL: postgresql+asyncpg://postgres:postgres@postgres:5432/ppt_ai_bot
    REDIS_URL: redis://redis:6379/0
  depends_on:
    postgres:
      condition: service_healthy
  volumes:
    - ./uploads:/app/uploads    # 上传文件持久化
```

**关键点：**
- `depends_on` + `condition: service_healthy` 确保数据库就绪后再启动
- 数据库URL使用容器名 `postgres` 而非 `localhost`
- uploads目录挂载到宿主机，容器重建不丢文件

### 2.4 前端（Nginx）

```yaml
frontend:
  build: ./frontend
  ports:
    - "4200:80"
  depends_on:
    - backend
```

前端构建后由Nginx托管静态文件，并反向代理API请求到后端。

---

## 三、Nginx配置经验

```nginx
server {
    listen 80;
    client_max_body_size 100m;    # 上传限制放宽到100MB

    location / {
        root /usr/share/nginx/html;
        try_files $uri $uri/ /index.html;    # SPA路由支持
    }

    location /api/ {
        proxy_pass http://backend:4199;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }

    location /ws/ {
        proxy_pass http://backend:4199;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";    # WebSocket升级
    }
}
```

**踩坑：**
- `client_max_body_size` 默认1MB，上传模板/参考文件会被拒绝，需调到100m
- WebSocket代理必须设置 `Upgrade` 和 `Connection` 头
- SPA应用必须用 `try_files` 回退到 `index.html`，否则刷新页面404

---

## 四、开发与生产环境差异

| 配置项 | 开发环境 | 生产环境 |
|--------|----------|----------|
| 后端启动 | `uvicorn --reload` | `gunicorn -w 4 -k uvicorn.workers.UvicornWorker` |
| 数据库 | `docker-compose up postgres redis` | 全部服务 `docker-compose up -d` |
| 前端 | `npm run dev`（Vite热更新） | Nginx托管构建产物 |
| 日志级别 | DEBUG | INFO |
| CORS | 允许localhost | 限定生产域名 |

---

## 五、常用命令

```bash
# 只启动基础服务（开发模式）
docker-compose up -d postgres redis

# 启动全部服务
docker-compose up -d

# 查看日志
docker-compose logs -f backend

# 重建单个服务
docker-compose up -d --build backend

# 进入容器调试
docker-compose exec backend bash

# 数据库迁移（在容器内执行）
docker-compose exec backend alembic upgrade head
```

---

## 六、实践经验

1. **healthcheck是必须的**：没有健康检查，后端可能在数据库未就绪时启动并报错
2. **数据持久化**：数据库和上传文件必须挂载volume，否则容器重建后数据全丢
3. **容器名作为主机名**：Docker Compose网络中，服务名就是DNS名，用 `postgres` 而非 `localhost`
4. **Nginx上传限制**：默认1MB太小，文件上传场景必须调大 `client_max_body_size`
5. **WebSocket代理**：Nginx默认不支持WebSocket，需要手动设置协议升级头
6. **环境变量管理**：敏感信息（API Key等）通过 `.env` 文件注入，不硬编码在docker-compose.yml中
