# OmniPanel Backend Agent 约定

- 后端使用 Python 3.12.4 + FastAPI + Pydantic v2，按领域模块组织：`app/modules/<module>/{controllers,services,repositories,models,dto}`，共享基础设施在 `app/core/`。
- 模块依赖方向严格单向：`controllers → services → repositories → models`；Controller 禁止 import Repository。
- 模块之间禁止直接 import 彼此的业务代码，数据交互统一通过 FastAPI 路由完成；公共装配放在 `app/core/container.py`。
- 当前模块：
  - `panel`：通用面板定义/实例/快照与聚合投影（JSON 仓储）。
  - `xiuxian`：真实修仙 OL 地基（SQLite 世界状态、NPC 程序层、LLM 叙事层 stub）。
- 新增面板场景优先通过 `data/panel_definitions.json` 与 `data/panel_instances.json` 定义/实例化，不改业务代码。
- 所有文件引用使用 `file:///` 可点击链接，回答使用结构化表格与具体路径。
