# Gitingest Repomix 中文自托管版

这个仓库是基于 [coderamp-labs/gitingest](https://github.com/coderamp-labs/gitingest) 的自托管分支，保留原生 Python 打包路径，并增加了可选的 [Repomix](https://github.com/yamadashy/repomix) 高级打包引擎和简体中文 Web UI。它不是简单把两个工具放在一起，而是把 Gitingest 的轻量入口、Repomix 的高级输出能力、自托管部署和中文交互整合到同一套服务里。

Gitingest 的目标很简单：把一个 Git 仓库或本地目录整理成适合交给 LLM 阅读的单份文本，包括项目概览、目录结构和文件内容。

## 这个版本的优势

- **轻量和高级并存**：默认仍走 Gitingest 原生 Python 引擎，启动快、依赖少；只有在选择 XML、Markdown、Plain、压缩、去注释等高级能力时，才自动切换到 Repomix。
- **更贴近日常喂给 AI 的工作流**：支持远程仓库、本地目录、私有仓库 PAT、ZIP/文件夹上传、include/ignore 规则和选中文件重新打包，不需要在多个工具之间来回转换。
- **输出格式更灵活**：既保留 Gitingest 的 Digest 输出，也能使用 Repomix 的 XML、Markdown、Plain 等格式，方便投喂不同模型、Agent、知识库或自动化脚本。
- **中文自托管体验更完整**：Web UI 使用简体中文，默认配置偏向本地和内网部署，并移除了上游公开服务相关的默认发布、统计和品牌配置。
- **服务端能力可扩展**：FastAPI 服务层保留限流、S3/MinIO 缓存、Prometheus 指标和 Sentry 等能力，适合从个人本地工具逐步扩展到团队内部服务。
- **提交前更干净**：仓库已经补充 `.gitignore`、`.dockerignore` 和提交检查说明，测试文件保留在源码中，缓存、日志、虚拟环境、IDE 配置和本地产物不会进入 Git。

## 主要能力

- 默认使用原生 Python 引擎，启动快，不依赖 Node.js。
- 高级选项自动切换到 Repomix 引擎，支持 XML、Markdown、Plain 输出、压缩、去注释、去空行、行号和安全提示。
- Web UI 使用简体中文，支持仓库 URL、私有仓库 PAT、本地 ZIP/文件夹上传和选中文件重新打包。
- CLI 和 Python API 可直接用于脚本、CI、Notebook 或自动化工具。
- 自托管服务基于 FastAPI，支持限流、Prometheus 指标、Sentry、S3/MinIO 缓存。

## 引擎路径

| 场景 | 引擎 | 说明 |
| --- | --- | --- |
| 默认 Digest 输出，无高级选项 | Native | `ingestion.py` -> `output_formatter.py` |
| XML/Markdown/Plain、压缩、去注释等高级选项 | Repomix | `repomix_bridge.py` -> `npx repomix` |

克隆、PAT、S3 缓存和限流统一先经过 `src/server/query_processor.py`，之后再选择 Native 或 Repomix。

## 环境要求

- Python 3.8+，推荐 3.13。
- Git。
- Node.js 22+ 和 `repomix`，仅在使用高级打包选项时需要。
- Docker 可选，用于自托管部署。

## 本地开发

```bash
python -m venv .venv
.\.venv\Scripts\Activate.ps1  # Windows PowerShell

pip install -e ".[server,dev]"
npm install -g repomix        # 仅高级打包选项需要

uvicorn server.main:app --reload --app-dir src
```

服务启动后访问：

- Web UI: <http://127.0.0.1:8000>
- API 文档: <http://127.0.0.1:8000/docs>
- 健康检查: <http://127.0.0.1:8000/health>

## CLI 用法

```bash
# 打包本地目录，默认写入 digest.txt
gitingest .

# 打包远程仓库
gitingest https://github.com/user/repo

# 输出到 stdout，便于管道传给其他工具
gitingest https://github.com/user/repo -o -

# 只包含指定文件
gitingest https://github.com/user/repo -i "*.py" -i "*.md"

# 排除不需要的路径
gitingest https://github.com/user/repo -e "tests/*" -e "*.png"

# 私有仓库
$env:GITHUB_TOKEN = "your_token"
gitingest https://github.com/user/private-repo
```

高级打包示例：

```bash
# XML 输出并启用代码压缩
gitingest ./my-project --output-style xml --compress

# Markdown 输出，去掉注释和空行
gitingest https://github.com/user/repo \
  --output-style markdown \
  --remove-comments \
  --remove-empty-lines
```

查看完整 CLI 参数：

```bash
gitingest --help
```

## Python 用法

```python
from gitingest import ingest

summary, tree, content = ingest("https://github.com/user/repo")
```

异步用法：

```python
import asyncio
from gitingest import ingest_async

summary, tree, content = asyncio.run(ingest_async("./my-project"))
```

Notebook 中可以直接使用 `await`：

```python
from gitingest import ingest_async

summary, tree, content = await ingest_async("./my-project")
```

## Web API

### `POST /api/ingest`

打包远程仓库。

```json
{
  "input_text": "https://github.com/user/repo",
  "max_file_size": 5120,
  "pattern_type": "exclude",
  "pattern": "",
  "output_style": "digest",
  "compress": false,
  "remove_comments": false,
  "remove_empty_lines": false,
  "show_line_numbers": false,
  "output_parsable": false,
  "file_summary": true,
  "directory_structure": true,
  "include_patterns": "",
  "ignore_patterns": ""
}
```

### `POST /api/repack`

基于上一次结果，只重新打包选中的文件。请求体继承 `/api/ingest` 参数，并增加：

```json
{
  "selected_files": ["src/main.py", "README.md"]
}
```

### `POST /api/ingest/upload`

上传 ZIP 或文件夹并打包。本地上传在启用 S3 缓存时会被禁用，避免临时文件和缓存状态不一致。

## Docker

镜像内已安装 Node.js 22 和全局 `repomix`，可以直接使用高级打包选项。

```bash
docker build -t gitingest .
docker run --rm -p 8000:8000 gitingest
```

使用 Compose：

```bash
# 开发模式，包含 MinIO
docker compose --profile dev up --build

# 生产模式
docker compose --profile prod up -d
```

如果发布到自己的镜像仓库，记得更新 `compose.yml` 中的镜像名，或使用本地 build。

## 常用环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | 允许访问的 Host；部署公网时改成你的域名 |
| `GITHUB_TOKEN` | 空 | 私有 GitHub 仓库访问令牌 |
| `GITINGEST_METRICS_ENABLED` | 未启用 | 设置任意值后启动 Prometheus 指标服务 |
| `GITINGEST_METRICS_HOST` | `127.0.0.1` | 指标服务监听地址 |
| `GITINGEST_METRICS_PORT` | `9090` | 指标服务端口 |
| `GITINGEST_SENTRY_ENABLED` | 未启用 | 设置任意值后启用 Sentry |
| `GITINGEST_SENTRY_DSN` | 空 | Sentry DSN |
| `S3_ENABLED` | 未启用 | 启用 S3/MinIO 缓存 |
| `S3_ENDPOINT` | 空 | S3 或 MinIO Endpoint |
| `S3_ACCESS_KEY` | 空 | S3 Access Key |
| `S3_SECRET_KEY` | 空 | S3 Secret Key |
| `S3_BUCKET_NAME` | 空 | 缓存 Bucket |
| `S3_REGION` | `us-east-1` | S3 区域 |
| `S3_ALIAS_HOST` | 空 | 公开下载域名或 CDN |
| `REPOMIX_ENABLED` | `true` | 是否允许高级 Repomix 引擎 |
| `REPOMIX_COMMAND` | `npx repomix` | Repomix 命令；Docker 中默认为 `repomix` |
| `REPOMIX_TIMEOUT_SEC` | `300` | Repomix 超时时间 |
| `REPOMIX_FALLBACK_NATIVE` | `false` | Repomix 失败时是否回退到 Native |
| `ZIP_MAX_UNCOMPRESSED_MB` | `100` | 上传 ZIP 解压后的最大体积 |
| `APP_REPOSITORY` | 空 | 页面中展示的源码仓库链接；发布 fork 时建议设成自己的仓库 |
| `APP_VERSION` | `unknown` | 页面展示版本 |
| `APP_VERSION_URL` | 空 | 页面版本链接 |

完整示例见 [.env.example](./.env.example)。

## 目录说明

| 路径 | 说明 |
| --- | --- |
| `src/gitingest/ingestion.py` | Native 打包逻辑 |
| `src/gitingest/output_formatter.py` | Native 输出格式 |
| `src/gitingest/repomix_bridge.py` | Repomix CLI 桥接 |
| `src/gitingest/schemas/pack_options.py` | 打包选项和引擎选择 |
| `src/gitingest/utils/ignore_patterns.py` | 默认忽略规则 |
| `src/gitingest/utils/pattern_utils.py` | include/ignore 处理和 `.gitignore` 合并 |
| `src/server/query_processor.py` | Web/API 请求处理、缓存和引擎分流 |
| `src/server/routers/ingest.py` | ingest、repack、upload API |
| `src/server/ui_strings_zh.py` | 简体中文 UI 文案 |
| `src/server/templates/components/git_form.jinja` | 表单和高级选项 UI |
| `src/static/js/git_form.js` | 表单交互 |
| `docs/repomix-integration.md` | Repomix 集成设计记录 |

## 测试和提交前检查

```bash
pytest
pre-commit run --all-files
```

提交前请确认不要把这些内容放进 Git：

- `.env`、真实令牌、S3 密钥、Sentry DSN。
- `.pytest_cache/`、`__pycache__/`、`*.log`、覆盖率文件。
- `digest.txt`、`history.txt`、`pytest-full-out.txt` 等本地运行产物。
- 虚拟环境、构建产物、`node_modules/`。
- 个人 IDE 配置；仓库默认忽略 `.vscode/` 和 `.idea/`。

如果这是你自己的 GitHub 仓库，还建议在发布前检查：

- 部署环境中的 `APP_REPOSITORY`、`APP_VERSION_URL` 是否设成你的仓库地址。
- `.github/workflows/` 中是否只保留你真正需要的 CI/CD。
- `compose.yml` 的生产镜像名是否指向你的镜像仓库。

## 许可证和来源

本项目继承 Gitingest 的 MIT License。Repomix 也是 MIT License，本仓库通过 CLI 调用 Repomix，不复制其源码。
