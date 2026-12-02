# 闲鱼自动回复系统

基于 FastAPI + React + MySQL + Redis + Playwright 的闲鱼多账号自动化系统。

主系统负责账号管理、消息收发、自动回复、自动发货、商品发布与后台管理；`promotion` 子项目负责返佣账号、选品规则、素材库、发布规则、删除规则和相关修复任务。

此仓库是 [zhinianboke/xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply) 的自托管分支。店铺后台展示本地站点公告，安装本分支请使用下方的源码构建步骤。

## 功能概览

### 主系统

| 功能 | 简介 |
| --- | --- |
| 多账号管理 | 闲鱼多账号登录、状态管理、Cookie 维护与续期 |
| 自动回复 | 文本、图片、API 关键词、默认回复及商品专属回复 |
| AI 回复 | 大模型上下文对话、智能回复及可选的生成前确认消息 |
| 在线聊天 | 会话管理、消息收发与聊天记录 |
| 自动发货 | 卡券与虚拟商品发货、自动补发及发货记录 |
| 商品发布 | 素材库、地址库、AI 上架、单品与批量发布、定时发布及自动续售 |
| 订单与评价 | 订单同步、状态跟踪、自动评价及求小红花 |
| 商品采集与分销 | 商品采集、货源管理、分销对接与结算 |
| 用户管理 | 用户查询、角色权限、账号启停、余额调整与结算记录 |
| 通知管理 | 多渠道消息、发货、账号状态及上新监控通知 |
| 安全设置 | 注册与登录限流、账号锁定、邮箱后缀及 IP 限制 |
| 定时任务 | 系统任务间隔配置、启停、手动执行及安全频率检查 |
| 日志查询 | 注册、登录、邮件、安全、回复、发货、发布与风控日志（安全日志自动保留最近 20 天） |
| 系统管理 | 系统设置、本地公告、反馈与支付充值 |
| 服务维护 | 使用管理员分销秘钥查询服务状态、在线账号与全局总数，以及重启三个后端服务 |
| 仪表盘 | 管理员全局、今日及本人统计按查询来源独立加载，提供订单金额趋势 |
| 远程接口 | Token 远程获取、账号查询、Cookie 同步、商品发布、订单及消息日志查询 |

### 返佣子系统

| 功能 | 简介 |
| --- | --- |
| 返佣账号 | 账号登录、状态管理与 Cookie 维护 |
| 选品规则 | 按规则选品并写入素材库 |
| 素材库 | 商品文案、图片、淘口令、短链、库存及发布状态管理 |
| 发布与删除规则 | 定时发布、删除返佣商品 |
| 补偿任务 | 商品 ID 回写、短链修复与卡券补偿 |

### 移动端

提供 Android 客户端，支持消息、订单、商品和账号管理。详见 [移动端说明](xianyu-mobile/README.md)。

## 技术栈

后端采用 FastAPI、SQLAlchemy、MySQL、Redis、Playwright 和 APScheduler；网页采用 React、TypeScript、Vite 和 TailwindCSS；支持 Docker Compose 部署。

## 快速开始

### 通过 Docker Compose 安装本分支

在 Linux 或 WSL2 中准备 Git、Docker Engine 和 Compose 插件。首次安装需要连接镜像和软件包仓库。

```bash
git clone https://github.com/codeleizy/xianyu-auto-reply.git
cd xianyu-auto-reply
docker compose build
docker compose up -d
```

默认管理地址为 `http://127.0.0.1:9000`。数据库密码和 JWT 签名密钥可在首次启动前通过仓库根目录的 `.env` 设置，变量名见 [Compose 配置](docker-compose.yml)。上游提供的一键安装、更新脚本及成品镜像对应上游发行版。

更新时先在仓库目录拉取本分支并完成构建，再切换服务：

```bash
git pull --ff-only
docker compose build && docker compose up -d
```

使用 `docker compose ps` 查看状态，`docker compose logs --tail=100` 查看近期日志。

### 极验配置（可选）

极验接入参数见 [环境变量示例](backend-web/.env.example)。Docker 在原部署目录的 `.env` 配置，远程数据库部署使用 `.env.remote`。源码和桌面启动器使用 `backend-web/.env`，返佣子系统使用 `promotion/backend/.env`。未配置的项沿用原默认值。修改后重新创建 Docker 应用容器，或重启对应的源码服务。

### 直接运行源码

准备 Python 3.11+、Node.js 18+、MySQL 8 和 Redis，克隆仓库。以下命令以 Linux / macOS 为例。

1. 分别将 [Backend-Web](backend-web/.env.example)、[WebSocket](websocket/.env.example)、[Scheduler](scheduler/.env.example) 的 `.env.example` 复制为同目录下的 `.env`，已有文件保留。填写相同的数据库及 Redis 连接信息，提前创建数据库；服务间 URL 按实际地址填写。三个服务的 `STATIC_DIR` 指向同一绝对目录，Backend-Web 与 Scheduler 的 `BACKUP_DIR` 也指向同一绝对目录。MySQL 的 `max_connections` 应覆盖所有服务连接池上限并预留管理连接，单实例默认配置建议不少于 4000。
2. 为三个后端分别打开终端，进入 `backend-web`、`websocket`、`scheduler` 目录，各执行一次：

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   python -m pip install -e .
   ```

   Windows 激活命令为 `.venv\Scripts\activate.bat`（CMD）或 `.\.venv\Scripts\Activate.ps1`（PowerShell）。

   在 WebSocket 的虚拟环境中安装浏览器：

   ```bash
   python -m playwright install chromium
   python -m patchright install chromium
   ```

   Linux 缺少浏览器系统依赖时，使用 `python -m playwright install --with-deps chromium`。

3. 在各服务终端执行 `python main.py`，先启动 Backend-Web 并等待数据库初始化成功，再启动 WebSocket 和 Scheduler。
4. 在仓库根目录打开另一个终端启动网页：

   ```bash
   cd frontend
   npm ci
   npm run dev
   ```

   默认访问 `http://127.0.0.1:9000`；后端地址不同则在 `frontend/.env.local` 配置 `VITE_BACKEND_SERVICE_URL`。

更新直接运行的源码时，在仓库根目录执行 `git pull --ff-only`。在三个后端的虚拟环境中重新安装 Python 依赖，在 WebSocket 的虚拟环境中重新执行浏览器安装命令。然后在前端目录执行 `npm ci`，再重启四个进程。有本地修改时先保存或合并修改，保留已有 `.env`。

商品搜索和数据罗盘采集通过内部 HTTP 调用 WebSocket，更新时将 Backend-Web 和 WebSocket 升级到同一版本。

主系统的表结构和初始数据统一由 Backend-Web 在启动时检查并补齐。升级时先更新并等待 Backend-Web 初始化成功，再启动同版本的 WebSocket 和 Scheduler。首次为历史量较大的自动回复日志表补齐索引时，建议安排在低峰期。

### Docker 访问配置

Docker 前端端口仅绑定本机，默认 `FRONTEND_PORT=9000`；后端不发布宿主机端口。通过同机 Nginx / 宝塔反向代理访问，在实际代理 `location` 中配置：

```nginx
proxy_pass http://127.0.0.1:9000;
proxy_http_version 1.1;
proxy_set_header Host $host;
proxy_set_header Upgrade $http_upgrade;
proxy_set_header Connection "upgrade";
proxy_set_header X-Forwarded-For $remote_addr;
proxy_set_header X-Real-IP $remote_addr;
proxy_read_timeout 86400s;
```

代理端口与 `.env` 或 `.env.remote` 中的 `FRONTEND_PORT` 保持一致，通过配置的域名访问。公网使用时，将 `FRONTEND_PUBLIC_URL` 配置为真实访问地址；直接运行源码时还需检查 `BACKEND_WEB_PUBLIC_URL`，以确保文件和提货链接可访问。

### 返佣子系统

返佣子系统单独运行：将 [推广后端配置](promotion/backend/.env.example) 复制为同目录的 `.env` 并填写与主系统相同的数据库、Redis 及共享静态目录；在 `promotion/backend` 创建并激活虚拟环境，执行 `python -m pip install -e .` 和 `python main.py`。另开终端在 `promotion/frontend` 执行 `npm ci` 和 `npm run dev`，默认访问 `http://127.0.0.1:9001`。

### 首次登录

全新数据库初始化成功后，默认管理员账号为 `admin`，密码为 `admin123`，登录后修改密码。已有管理员账号和密码不会被重置。

## 许可证

本项目采用 [GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE) 开源协议。

**⚠️ 禁止商业用途：本项目仅供学习研究使用，严禁任何形式的商业用途。**

## 免责声明

本项目仅供技术学习和研究使用，使用者需自行承担使用风险。请遵守相关平台的使用条款和法律法规。

- 本项目不对使用本系统造成的任何后果负责
- 请勿用于违反闲鱼平台规则的行为
- 请勿用于商业用途
- 使用本系统可能存在账号风险，请谨慎使用

## 🧸 特别鸣谢

本项目参考了以下开源项目：

- **[XianYuApis](https://github.com/cv-cat/XianYuApis)** - 提供了闲鱼API接口的技术参考
- **[XianyuAutoAgent](https://github.com/shaxiu/XianyuAutoAgent)** - 提供了自动化处理的实现思路
- **[myfish](https://github.com/Kaguya233qwq/myfish)** - 提供了扫码登录的实现思路


感谢这些优秀的开源项目为本项目的开发提供了宝贵的参考和启发！
