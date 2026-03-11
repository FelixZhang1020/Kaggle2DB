# Kaggle2DB

[English](./README.md) | [简体中文](./README.zh-CN.md)

Kaggle2DB 是一个本地优先的 Web 应用，可将 Kaggle 数据集导入 PostgreSQL 或 DuckDB，对 CSV 结构进行分析，并在 UI 中提供元数据与数据预览能力。

## 功能特性
- 支持通过 Kaggle URL 或 slug（`owner/dataset`）发起导入。
- 首次运行可选择存储后端：
  - PostgreSQL（Docker/本地）
  - DuckDB（本地单文件）
- 导入模式：
  - `sample`：每个文件导入 N 行
  - `full`：导入全量数据
- 每次导入必须指定目标 schema。
- 已存在数据集会进行重复检查，并提示是否更新。
- 数据探索器支持：
  - 数据集元数据
  - 表列表
  - 列级画像
  - 行级预览
- Kaggle 凭证可在 UI（`/settings`）维护，并同步写入 `.env`。

## 技术栈
- FastAPI + Jinja 模板
- SQLAlchemy
- Pandas
- PostgreSQL / DuckDB
- Docker Compose（可选，用于本地 Postgres）

## 快速开始

### 1. 克隆并安装依赖
```bash
git clone <your-repo-url>
cd Kaggle2DB
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### 2. 启动数据库（若使用 Postgres）
```bash
docker compose up -d postgres
```

可选：启动 pgAdmin
```bash
docker compose --profile tools up -d pgadmin
```

默认端口：
- 应用：`18000`
- Postgres：`55432`
- pgAdmin：`55050`

### 3. 启动应用
```bash
uvicorn app.main:app --host 0.0.0.0 --port 18000
```

打开：
- `http://localhost:18000`

### 4. 首次运行配置
访问 `http://localhost:18000/setup-storage`：
- 选择 `postgres` 并填写 host/port/db/user/password
- 或选择 `duckdb` 并设置本地文件路径

### 5. 配置 Kaggle 凭证
方式 A：在 UI 中配置（`http://localhost:18000/settings`）  
方式 B：在 `.env` 中配置
```env
KAGGLE_USERNAME=your_username
KAGGLE_KEY=your_key
```

### 6. 使用示例数据集测试
- `https://www.kaggle.com/datasets/olistbr/marketing-funnel-olist`
- `https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce`

## 主要页面
- `/` 流程页（Process）
- `/ingestions` 新建导入 + 运行进度
- `/datasets` 数据集目录
- `/explorer` Schema/表/行探索
- `/settings` Kaggle 来源设置
- `/setup-storage` 存储后端设置

## 核心 API
- `GET /api/health`
- `GET /api/storage/status`
- `PUT /api/storage/config`
- `POST /api/ingestions`
- `GET /api/runs`
- `GET /api/datasets`
- `GET /api/datasets/{dataset_id}`
- `GET /api/datasets/{dataset_id}/preview?file_id=...`
- `GET /api/db/catalog`
- `GET /api/db/preview?schema=...&table=...&limit=...`
- `GET /api/settings/kaggle`
- `PUT /api/settings/kaggle`

## 数据模型概览
- `meta.datasets`：数据集级元数据
- `meta.dataset_files`：文件级元数据
- `meta.columns`：列级画像元数据
- `meta.ingestion_runs`：运行状态、进度、错误
- `<target_schema>.*`：每次导入写入的业务数据表

## 发布到 GitHub
如果当前目录还不是 git 仓库：
```bash
git init
git add .
git commit -m "Initial commit: Kaggle2DB"
git branch -M main
git remote add origin https://github.com/<your-user>/<your-repo>.git
git push -u origin main
```

如果已经有仓库：
```bash
git add .
git commit -m "Update docs and project metadata"
git push
```

## 许可证
MIT，详见 `LICENSE`。
