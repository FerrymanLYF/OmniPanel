# 后端 .env → 环境变量 → LLM 配置接入方案

## 一、目标与边界

在 `backend/` 新增本地 `.env`，集中声明 LLM 配置（API Key、模型名、OpenAI 兼容 URL、超时等）。应用**不直接读取 `.env`**：由启动脚本把键值注入**当前进程环境变量**，`config.py` 仍只通过 `os.environ` 读取，保持“环境变量唯一来源”的边界。

已确认的两个决策：
- 落地方式：**仅注入启动进程**（不改 Windows 用户级/系统级环境变量）。
- 启用方式：**显式 provider 开关**（`.env` 中 `OMNIPANEL_LLM_PROVIDER=openai` 才走真实模型，缺省仍为 `stub`）。

不做的事：不引入 `python-dotenv` 等应用内 .env 解析依赖；不写入真实密钥；不改变 `v1.1.0` 已实现的叙事过滤、失败兜底与 strict 语义。

## 二、现状分析（已核对）

| 现状 | 证据 |
| --- | --- |
| `.env.example` 存在但**从未入库** | `git ls-files backend/.env.example` 为空；`backend/.gitignore` 第 19–21 行 `.env` / `.env.*` 命中了它 |
| 根目录也忽略 `.env` 与 `.env.*` | 根 `.gitignore` “环境与日志”段 |
| `.env` 当前不存在 | `backend/` 下仅有 `.env.example`（648 B） |
| 应用只读环境变量，不读 .env | `config.py` 的 `_env()`/`_env_bool()`；`llm_provider.py` 用 `os.environ.get(api_key_env)` |
| LLM 配置只有 yaml 来源，缺 `OPENAI_MODEL`/`OPENAI_BASE_URL` 覆盖 | `config.py` 第 91–98 行：provider/model/base_url/timeout 均直接取 yaml |
| 启动脚本不加载任何 env 文件 | `scripts/start-backend.ps1` 直接 `uvicorn` |
| provider 已支持 strict/回落与 `/api/ready.llm_active` | `llm_provider.create_narrator(..., strict)`、`container.active_llm_name()` |

## 三、配置项设计（参考 OpenAI SDK 约定）

| 变量名 | 示例 | 说明 |
| --- | --- | --- |
| `OPENAI_API_KEY` | `sk-...`（留空） | 密钥，OpenAI 官方 SDK 标准变量名 |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI SDK 支持的环境变量，可指向自建/代理网关 |
| `OPENAI_MODEL` | `gpt-4o-mini` | 模型名（官方无标准 env，取通用命名） |
| `OPENAI_TIMEOUT_SECONDS` | `10` | 请求超时秒数 |
| `OMNIPANEL_LLM_PROVIDER` | `stub` / `openai` | 显式启用开关 |
| `OMNIPANEL_LLM_STRICT` | `false` | 缺密钥/缺 model 时是否启动失败 |

可选注释块（默认不启用）：`OMNIPANEL_HOST` / `OMNIPANEL_PORT` / `OMNIPANEL_DATA_DIR` / `OMNIPANEL_RATE_LIMIT_REQUESTS`。

优先级：**环境变量 > `config.yaml` > 代码默认值**。

## 四、改动明细

### 1. `backend/.env`（新建，本地、被忽略、不提交）

内容为上述变量，`OPENAI_API_KEY=` 留空、`OMNIPANEL_LLM_PROVIDER=stub`，并附中文注释说明“填好 key 后把 provider 改为 openai”“本文件已被 .gitignore 忽略，禁止提交”。不写入任何真实密钥。

### 2. `backend/.env.example`（更新并纳入版本库）

与 `.env` 同结构、同注释，去掉“项目不会自动加载 .env”的旧描述，改为“复制为 .env 后由 `scripts\start-backend.ps1` 注入当前进程”，并说明各变量作用。

### 3. 忽略规则修正（让模板可入库、密钥仍被忽略）

- 根 `.gitignore` 与 `backend/.gitignore` 的 env 段改为：

```gitignore
.env
.env.*
!.env.example
```

- 验证：`git check-ignore -v backend/.env.example` 应无输出；`git status` 中 `.env` 不出现、`.env.example` 可添加。

### 4. `scripts/load-env.ps1`（新建）

职责：解析 `.env` 并注入**当前进程**环境变量。

- 参数：`-Path`（默认 `<repo>/backend/.env`）、`-Required`（文件缺失时抛错，默认仅告警）、`-Print`（只打印将加载的键与脱敏值，便于验证）。
- 解析规则：跳过空行与 `#` 注释；匹配 `KEY=VALUE`；去掉值两端成对引号；未加引号时去掉 ` #` 之后的注释；键名必须匹配 `[A-Za-z_][A-Za-z0-9_]*`。
- **空值不回写**：`OPENAI_API_KEY=` 这类空值不设置，避免把已有系统环境变量清空。
- 注入方式：`[Environment]::SetEnvironmentVariable(name, value, "Process")`，对调用方进程可见（`start-backend.ps1` 里 `&` 调用同样生效）。
- 输出：`已加载 N 项` + 键名列表；含 `KEY` / `TOKEN` / `SECRET` / `PASSWORD` 的值统一显示为 `***`，不打印正文。
- 文件编码按 UTF-8 读取。

### 5. `scripts/start-backend.ps1`（接线）

- 新增参数 `-SkipEnvFile`。
- 启动 uvicorn 前：若 `backend/.env` 存在且未跳过，调用 `load-env.ps1` 并打印“已加载 backend/.env（仅当前进程）”。
- 其余行为（venv 校验、host/port）不变。

### 6. `backend/app/core/config.py`（环境变量接入）

在 `load_settings` 中改为环境变量优先：

| 字段 | 读取顺序 |
| --- | --- |
| `llm_provider` | `OMNIPANEL_LLM_PROVIDER` → yaml `llm.provider` → `stub` |
| `llm_model` | `OPENAI_MODEL` → `OMNIPANEL_LLM_MODEL` → yaml → `""` |
| `llm_base_url` | `OPENAI_BASE_URL` → `OMNIPANEL_LLM_BASE_URL` → yaml → `https://api.openai.com/v1` |
| `llm_timeout_seconds` | `OPENAI_TIMEOUT_SECONDS` → `OMNIPANEL_LLM_TIMEOUT_SECONDS` → yaml → `10` |
| `llm_strict` | `OMNIPANEL_LLM_STRICT` → yaml（现状保留） |

新增 `_env_float()` 辅助，非法数字时抛带变量名的 `ValueError`（启动即失败，提示明确）。模块 docstring 补充上述变量清单与优先级。

`llm_provider.py`、`container.py`、`/api/ready` 无需改动：密钥仍由 `settings.llm_api_key_env` 指定的 `OPENAI_API_KEY` 读取，`llm_active` 继续反映实际生效叙事器。

### 7. 测试：`backend/tests/test_llm_env.py`（新建）

1. `test_env_overrides_yaml_for_llm`：临时 yaml 写 `stub/空 model`，monkeypatch 设置 `OMNIPANEL_LLM_PROVIDER=openai`、`OPENAI_MODEL`、`OPENAI_BASE_URL`、`OPENAI_TIMEOUT_SECONDS`，断言 `load_settings` 取到环境变量值。
2. `test_empty_env_falls_back_to_yaml`：把变量设为空串，断言回落到 yaml 值（验证 `_env` 忽略空值）。
3. `test_invalid_timeout_raises_clear_error`：`OPENAI_TIMEOUT_SECONDS=abc` 抛 `ValueError` 且消息包含变量名。
4. `test_env_drives_narrator_selection`：设置 `OMNIPANEL_LLM_PROVIDER=openai` + `OPENAI_MODEL` + `OPENAI_API_KEY`，用上述 settings 调 `create_narrator`，断言得到 `OpenAICompatibleNarrator` 且 `base_url` 来自 `OPENAI_BASE_URL`。
5. `test_load_env_script_masks_and_injects`（PowerShell 集成）：
   - 用 `subprocess` 调 `pwsh -NoProfile -ExecutionPolicy Bypass`；
   - 先 `-Print` 断言输出含键名且敏感值为 `***`；
   - 再执行 `& '<script>' -Path '<tmp .env>'; Write-Output $env:OPENAI_MODEL`，断言注入值正确；
   - 若环境无 `pwsh` 则 `pytest.skip`。

### 8. 文档同步

- `README.md` 配置说明：新增“`.env` 工作流”（复制模板 → 填 key → 用 `scripts\start-backend.ps1` 启动），写明“仅注入启动进程、不写系统环境变量、`.env` 不入库”，以及 env > yaml 优先级。
- `docs/发布与运维手册.md` 1.5 节：把“设置 `$env:OPENAI_API_KEY` 后启动”补充为“写进 `backend/.env` 后由启动脚本注入”，保留 strict/回落/`llm_active` 表格；提示如需持久化可自行用 `SetEnvironmentVariable(..., "User")`。
- 不改 `config.yaml` 的默认值（仍为 stub），避免未配 .env 时行为变化。

## 五、假设与决策

1. `.env` 只存在于本地：密钥安全优先，模板 `__example` 入库供他人复制。
2. 空值不覆盖已有环境变量：避免“模板空 key 把系统 key 清空”。
3. 不做持久化写入：按用户选择，不改注册表/用户环境；脚本退出后变量仅随进程消失。
4. 变量命名：密钥与 URL 沿用 OpenAI SDK 约定（`OPENAI_API_KEY`、`OPENAI_BASE_URL`），模型与超时用 `OPENAI_MODEL`、`OPENAI_TIMEOUT_SECONDS`，项目自有开关统一 `OMNIPANEL_*` 前缀。
5. 不新增 Python 依赖；应用侧仍只认 `os.environ`。

## 六、验证步骤（实现后执行）

1. `git check-ignore -v backend/.env.example` → 无输出；`git status --short` → 不出现 `.env`，出现 `.env.example`。
2. `pwsh -NoProfile -File scripts/load-env.ps1 -Print` → 打印 6 个键，`OPENAI_API_KEY` 显示 `***`。
3. 用 `scripts/start-backend.ps1` 启动 → 日志含“已加载 backend/.env”，`GET /api/ready` 返回 `llm_provider=stub`、`llm_active=stub`。
4. 临时把 `.env` 改为 `OMNIPANEL_LLM_PROVIDER=openai`、`OPENAI_MODEL=gpt-test`、key 留空 → 重启 → `llm_provider=openai`、`llm_active=stub`，日志出现 `stage=llm provider_fallback reason=missing_key`（验证显式开关 + 回落可观测）。
5. 恢复 `.env` 为 stub，`pytest tests -q` 全量通过（预计 139 + 5 = 144），`compileall` 通过。
6. 确认 `GET /api/talk`（柳娘）叙事链路正常，且响应/日志无密钥内容。
