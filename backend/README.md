# OmniPanel Backend

FastAPI 分层后端，用「定义对象 + 实例化对象」驱动通用角色状态与系统信息面板。

## 启动

```powershell
cd D:\real-life\OmniPanel\backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

- 在线 Swagger：`http://127.0.0.1:8000/docs`
- ReDoc：`http://127.0.0.1:8000/redoc`
- OpenAPI：`http://127.0.0.1:8000/openapi.json`

## 分层结构

```
app/
├── main.py              # FastAPI 入口
├── core/                # 配置与依赖装配
├── controllers/         # 表现层：HTTP 请求/响应
├── services/            # 业务逻辑层：面板组装、变化项、权限过滤
├── repositories/        # 数据访问层：JSON 仓储（协议隔离）
├── models/              # 领域模型
└── dto/                 # 数据传输对象
```

依赖方向：`controllers → services → repositories → models`，`dto` 跨层传递；Controller 禁止直接访问 Repository。

## 测试

```powershell
pytest tests/
```
