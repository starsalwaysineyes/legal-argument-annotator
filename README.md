# 法律论证标注与教学支持系统（Legal Argument Annotator）

面向法学院科研标注与课程教学的一体化 Web 系统，完整支持 **「命题标注 → 命题裁定 → 关系标注 → 关系裁定 → 成果导出」** 四阶段科研闭环，以及 **「指南学习 → 标准样例 → 两阶段练习与自动比对 → 个人掌握度 → 班级学情与定向练习」** 教学闭环。

代码严格对齐《软件需求规格说明（IEEE 830-1998）》与《设计文档 v1.1》：
- 后端：Python 3.12+（容器默认 3.13-slim-bookworm）+ Flask + Gunicorn（gthread）+ **psycopg 3 参数化 SQL**（无 ORM）
- 数据库：PostgreSQL 16（**53 张业务表**，`btree_gist` 防重叠排除约束，`pg_trgm` 检索，只读快照与审计不可变触发器）
- 异步任务：事务发件箱（`outbox_event`）+ 独立后台 Worker（邮件/通知、定稿自查评判、异步 ZIP 导出、定时清理）
- 前端：零构建原生 ES Module JS + CSS3 + 交互式 SVG 论证图（UI5 规范）+ IndexedDB 离线写队列
- 邮件沙箱：内置零依赖 SMTP 邮件沙箱（`scripts/mail_sandbox.py`，服务名 `mailpit`，Web 收件箱 <http://localhost:8025>）
- 基础镜像：默认指向 `public.ecr.aws/docker/library/*` 官方镜像源（可在 `.env` 中覆盖 `PYTHON_IMAGE` / `POSTGRES_IMAGE` / `CADDY_IMAGE` / `PIP_INDEX_URL`），国内网络免配 Docker Hub 代理即可构建

---

## 一、组件架构图

系统采用 **六层分层 + 依赖倒置（DIP）+ 四容器编排** 的组件架构。正式标注、教学练习与标准样例编辑共用同一套前端工作台组件与后端纯领域规则引擎，并通过独立数据表与异步 Outbox Worker 保持隔离与解耦：

```mermaid
flowchart TB
    subgraph BROWSER["1. 浏览器前端 · app/web/static（零构建原生 ES Module）"]
        direction LR
        SPA["路由与状态\nmain.js · store.js · ui.js"]
        VIEWS["业务视图（12 个）\n看板 · 指南 · 文书 · 任务\n裁定 · 练习 · 学情 · 运维"]
        WB["复用工作台组件\nprop_editor · rel_editor\ngraph.js（UI5 SVG）"]
        APICLI["API 客户端与离线队列\napi.js · IndexedDB\n断网暂存与自动重放"]
        SPA --> VIEWS --> WB
        VIEWS --> APICLI
        WB --> APICLI
    end

    PROXY["2. 反向代理（可选：Caddy / Nginx）· TLS 终止 · APP_BASE_PATH 子路径剥离"]

    subgraph APP["3. 应用运行层 · web 容器（:8000）+ worker 独立容器"]
        direction LR
        MW["请求拦截与模板\nmiddleware.py\n会话 · CSRF · RBAC"]
        API["REST API 蓝图\napp/web/api\n10 蓝图 / 114 路由"]
        SVC["应用服务层\napp/service（11 服务）\n事务边界 · 审计 · Outbox"]
        WORKER["worker 容器（独立进程）\n2s 轮询 SKIP LOCKED\n通知 · UC18 自查 · ZIP 导出"]
        MW --> API --> SVC
        WORKER -.->|"复用服务与导出器"| SVC
    end

    subgraph DOMAIN["4. 纯领域层 · app/domain（11 模块 · 零第三方依赖）"]
        direction LR
        PORTS["端口与策略\nports · policy · model\n不可变 PO / VO"]
        UC06["核心纵切服务\nPropSubmissionServiceImpl\nUC06 并发收敛"]
        RULES["规则与状态机\nRuleValidator · StageMachine\nnotation 规范键"]
        ALGO["领域算法\ncomparer · mastery\nassigner · layout"]
        PORTS ~~~ UC06 ~~~ RULES ~~~ ALGO
    end

    subgraph INFRA["5. 基础设施层 · app/infra + app/db.py"]
        direction LR
        REPO["PostgreSQL 仓储\nPgUnitOfWork 连接池\nsubmission_repo"]
        PARSER["文档与指南解析器\nDOCX · XLSX\nTXT · PDF"]
        EXPORT["成果与报表导出器\nJSON · Excel\nSVG · PNG / JPG"]
        UTIL["安全 · 存储 · 邮件\nArgon2id · storage\nSMTP mailer"]
        REPO ~~~ PARSER ~~~ EXPORT ~~~ UTIL
    end

    subgraph DATA["6. 数据与外部服务容器"]
        direction LR
        DB[("db 容器 · PostgreSQL 16\n53 业务表 · 4 不可变触发器\nbtree_gist 防重叠 · pg_trgm")]
        VOL[("共享文件卷 /data\ncases · guides\nexports · backups")]
        MAIL["mailpit 容器\nscripts/mail_sandbox.py\nSMTP :1025 · Web :8025"]
        DB -.->|"pg_dump 16 备份"| VOL
        VOL ~~~ MAIL
    end

    BROWSER -->|"HTTPS / JSON · Cookie + CSRF"| PROXY
    PROXY -->|"HTTP 127.0.0.1"| APP
    APP -->|"调用纯领域规则（单向依赖）"| DOMAIN
    APP -->|"读写事务 / 解析 / 导出"| INFRA
    DOMAIN o-.-|"基础设施反向实现 ports.py（DIP）"| INFRA
    INFRA -->|"psycopg 3 参数化 SQL · 文件 I/O · SMTP"| DATA

    classDef grp fill:#f8fafc,stroke:#cbd5e1,stroke-width:1px,color:#0f172a
    classDef client fill:#eef2ff,stroke:#3b5bdb,color:#0f172a
    classDef proxy fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef web fill:#e7f5ff,stroke:#1c7ed6,color:#0f172a
    classDef worker fill:#e6fcf5,stroke:#0ca678,color:#0f172a
    classDef domain fill:#f3f0ff,stroke:#7048e8,color:#0f172a
    classDef infra fill:#fff4e6,stroke:#d9480f,color:#0f172a
    classDef data fill:#ffffff,stroke:#334155,color:#0f172a

    class BROWSER,APP,DOMAIN,INFRA,DATA grp
    class SPA,VIEWS,WB,APICLI client
    class PROXY proxy
    class MW,API,SVC web
    class WORKER worker
    class PORTS,UC06,RULES,ALGO domain
    class REPO,PARSER,EXPORT,UTIL infra
    class DB,VOL,MAIL data
```

**关键组件边界说明**：
- **纯领域零依赖**：`app/domain/` 仅依赖 Python 标准库（通过 `tests/test_domain_purity.py` 的 AST 校验强制约束），`app/infra/` 反向实现 `ports.py` 接口。
- **异步解耦**：`web` 与 `worker` 通过 `outbox_event`、`export_record` 表及 `/data` 卷协作；`worker` 不暴露任何公网端口。
- **单一事实来源**：正式标注（`annotation_*`）、教学练习（`attempt_*`）与标准样例（`std_*`）共用 `prop_editor` / `rel_editor` / `graph.js` 与 `RuleValidator`，但数据物理分表隔离。
- **演示邮件闭环**：`mailpit` 容器运行内置零依赖 `scripts/mail_sandbox.py`，`web` 在 `SHOW_DEMO_HINT=true` 时通过 `/api/demo/emails` 安全代理，无需对外暴露 8025 端口。

---

## 二、一键启动（Docker Compose）

### 环境要求
- Docker Desktop / Docker Engine（含 `docker compose` v2+）
- 可用端口：`8080`（Web）、`8025`（Mailpit 邮件沙箱）、`5432`（PostgreSQL，仅监听 `127.0.0.1`）

### 1. 演示模式启动（推荐）

```bash
cp .env.example .env          # 可选，不复制也默认开启 SEED_DEMO=true
docker compose up -d --build
# 或直接执行：make up
```

首次启动会自动执行：
1. 等待 PostgreSQL 就绪
2. 执行 `migrations/001_init_schema.sql`（53 张表 + 约束）与 `002_triggers.sql`（不可变触发器）
3. 初始化管理员账号与 `system_config` 默认算法参数
4. 幂等灌入演示数据（`SEED_DEMO=true` 时）：
   - 9 名师生账号 + 1 个教学班（`2026秋 法学1班`，邀请码 `LAW2026A`）
   - 2 个指南版本：`v1.1`（含旧归类 `GM-C`）与 `v1.2`（`CURRENT`，含 6 类非论证成分、`SM-C` 移位、5 类关系）
   - 知识点树 + 自定义易混错误归因规则（`kp_error_rule`）
   - 7 份裁判文书 + 2 个任务（完整覆盖 `PROP_ANNOTATING` / `WAIT_PROP_JUDGE` / `REL_ANNOTATING` / `WAIT_REL_JUDGE` / `COMPLETED` 全部 5 个阶段，含嵌套反对关系 `A(7, A(6, J(3,4)→5))` 与 2 条待专家裁决）
   - 2 份标准样例、2 份针对性练习、5 名学生的历史作答与真实评判/掌握度/日汇总

访问地址：
- **系统首页**：<http://localhost:8080>
- **Mailpit 邮件沙箱**：<http://localhost:8025>
- **健康检查**：<http://localhost:8080/api/health>

- **演示快捷能力（`SHOW_DEMO_HINT=true` 时开启，生产模式自动关闭）**：登录页提供「模拟校内统一身份认证（SSO）」与 5 个角色一键免密演示登录（`POST /api/auth/demo-login`）；登录后顶部提供「演示切号」一键切换师生/裁定者/管理员会话，以及内置「模拟邮件箱」弹窗（无需暴露 8025 端口即可在页面内查收密码重置与通知邮件）。
- **子路径反代部署**：在 `.env` 设置 `APP_BASE_PATH=/secompute`（及 `APP_BIND_HOST=127.0.0.1`、`SESSION_COOKIE_SECURE=true`），配合 Caddy/Nginx `handle_path /secompute/* { reverse_proxy 127.0.0.1:8080 }` 即可无缝挂载到任意子路径。

### 2. 演示账号一览

| 角色 | 账号（学工号） | 姓名 | 密码 | 角色权限 | 建议体验路径 |
|---|---|---|---|---|---|
| 管理员 | `admin` | 系统管理员 | `Admin12345` | `ADMIN` | 用户/班级管理、审计日志、手动备份 |
| 教师/管理员 | `T001` | 李老师 | `Demo1234` | `TEACHER`, `ADMIN` | 指南管理与对比、文书导入、任务分配/进度、标准样例、班级学情、导出 ZIP |
| 裁定者/教师 | `T002` | 陈老师 | `Demo1234` | `JUDGE`, `TEACHER` | 命题裁定（`知民终 21 号`）、关系裁定（`民终 88 号`）、待专家裁决 |
| 裁定者 | `T003` | 张老师 | `Demo1234` | `JUDGE` | 关系裁定队列、待专家裁决 |
| 学生/标注员 | `2026001` | 林同学 | `Demo1234` | `STUDENT`, `ANNOTATOR` | 命题标注（`民终 1234 号`）、关系标注（`行终 45 号`）、正式自查（`民初 1180 号`）、练习中心与掌握度 |
| 学生/标注员 | `2026002`–`2026006` | 王/陈/赵/周/吴同学 | `Demo1234` | `STUDENT`, `ANNOTATOR` | 多人盲标隔离、已提交只读、练习对比 |

### 3. 生产/纯净模式（遵循 SRS DR17）

关闭演示数据与登录页提示，通过 Caddy 启用 TLS 1.2+：

```bash
cp .env.example .env
# 在 .env 中修改 SECRET_KEY、POSTGRES_PASSWORD、ADMIN_PASSWORD、DOMAIN，并设 SEED_DEMO=false、SHOW_DEMO_HINT=false
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

生产模式下，管理员首次登录会被强制要求修改初始密码。

---

## 三、目录结构

```text
legal-argument-annotator/
├── app/
│   ├── __init__.py          # Flask 应用工厂 create_app()
│   ├── config.py            # 环境变量配置
│   ├── db.py                # psycopg 3 连接池与 PgUnitOfWork
│   ├── domain/              # 纯领域层（零 Flask / psycopg / 第三方库依赖）
│   │   ├── model.py         # 不可变 PO / VO / Enum（对齐设计文档第 4 章）
│   │   ├── ports.py         # Repository / UnitOfWork / SubmissionPolicy 协议
│   │   ├── policy.py        # DefaultSubmissionPolicy / QuorumSubmissionPolicy
│   │   ├── submission_service.py # UC06 PropSubmissionServiceImpl（核心纵切）
│   │   ├── stage_machine.py # 严格单向状态机
│   │   ├── rule_validator.py# 统一规则校验器（命题/非论证/关系单一事实来源）
│   │   ├── notation.py      # 拓扑序、规范键、形式化符号、递归依赖
│   │   ├── comparer.py      # IoU 命题比对、三轮规范键关系比对、裁定聚类
│   │   ├── mastery.py       # 最近 10 次滑动窗口掌握度
│   │   ├── assigner.py      # 均匀自动分配（极差 ≤ 1）
│   │   └── layout.py        # 分层自动布局（多分量、破环、重心降交叉）
│   ├── service/             # 应用服务层（事务边界、RBAC、业务编排）
│   ├── infra/               # 基础设施层（仓储、Argon2id、存储、SMTP、解析器、导出器）
│   ├── worker/              # 独立后台 Worker（outbox_event + 异步导出 + 清理）
│   └── web/                 # Flask Blueprint REST API + 零构建 ES Module 前端
│       ├── api/             # REST 接口蓝图
│       ├── middleware.py    # 会话、CSRF、RBAC、统一错误处理
│       ├── templates/       # index.html
│       └── static/          # css/ 与 js/（api.js + IndexedDB、graph.js、views/*.js）
├── migrations/              # 001_init_schema.sql（53 表）+ 002_triggers.sql
├── scripts/                 # entrypoint.sh / migrate.py / init_admin.py / seed_demo.py / backup.sh / package_submit.sh
├── tests/                   # 领域纯度、算法单测、UC06 20 轮并发测试、API 端到端测试
├── Dockerfile
├── docker-compose.yml
├── docker-compose.prod.yml
├── Caddyfile
├── .env.example
├── requirements.txt         # 仅含依赖包与版本范围，不含任何环境包
├── Makefile
└── .github/workflows/ci.yml
```

---

## 四、常用命令

```bash
make up          # 复制 .env（若缺失）并构建启动全部容器
make down        # 停止并移除容器（保留数据库卷）
make reset       # 清空数据库卷并重新初始化启动
make logs        # 查看容器日志
make test-unit   # 运行领域纯度 + 算法 + UC06 并发单元测试
make test-e2e    # 对运行中的 http://127.0.0.1:8080 执行端到端测试
make package     # 使用 git archive 生成不含 .venv/.git/.env/data 的纯净提交 zip
```

---

## 五、测试与提交打包说明

- **纯净源码打包**：`make package` 调用 `git archive` 导出 `HEAD`，确保压缩包仅包含源码与配置文件，**绝不包含** `.venv`、`node_modules`、`__pycache__`、`.git`、`.env` 或数据库文件。
- **备份与恢复**：管理员可在后台「系统运维」一键触发 `scripts/backup.sh`（打包 `pg_dump` 自定义格式 + `/data/{cases,guides}`，自动清理超过 `BACKUP_RETENTION_DAYS` 天的历史包）。
