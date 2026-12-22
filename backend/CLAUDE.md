# OmniPanel Backend Agent 约定

- 后端使用 Python 3.12.4 + FastAPI + Pydantic v2，分层目录为 `app/{controllers,services,repositories,models,dto,core}`。
- 依赖方向严格单向：`controllers → services → repositories → models`；Controller 禁止 import Repository。
- 新增面板场景优先通过 `data/panel_definitions.json` 与 `data/panel_instances.json` 定义/实例化，不改业务代码。
- 所有文件引用使用 `file:///` 可点击链接，回答使用结构化表格与具体路径。
