"""请求限流：进程内滑动窗口，超限返回 429 并写可追踪日志。

定位（docs/项目整体排期表.md M5-05）：
- 保护写接口与世界节拍，避免单客户端刷写接口拖慢所有玩家；
- 只对非安全方法（POST/PUT/PATCH/DELETE）计数，GET 轮询与投影读取不限流；
- 单进程内存实现，多副本部署时由网关/Redis 承担（M6 部署项）；
- 健康检查、文档与静态资源不计入限流。
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

logger = logging.getLogger("app.xiuxian.rate_limit")

SKIPPED_PREFIXES = (
    "/docs",
    "/redoc",
    "/openapi.json",
    "/api/xiuxian/health",
)
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class RateLimiter:
    """固定窗口内按 key 计数；线程安全，供中间件与单测共用。"""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max(1, max_requests)
        self.window_seconds = max(1, window_seconds)
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> tuple[bool, float]:
        """返回 (是否放行, 需要等待的秒数)。超限时等待时间用于 Retry-After。"""
        current = time.monotonic() if now is None else now
        window_start = current - self.window_seconds
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= window_start:
                hits.popleft()
            if len(hits) >= self.max_requests:
                retry_after = max(0.0, hits[0] + self.window_seconds - current)
                return False, retry_after
            hits.append(current)
            if len(self._hits) > 1024:
                self._prune(window_start)
            return True, 0.0

    def _prune(self, window_start: float) -> None:
        for key in [k for k, hits in self._hits.items() if not hits or hits[-1] <= window_start]:
            self._hits.pop(key, None)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """对命中前缀的请求限流；key 取客户端地址，超限写日志并返回 429。"""

    def __init__(self, app, max_requests: int, window_seconds: int) -> None:
        super().__init__(app)
        self.limiter = RateLimiter(max_requests, window_seconds)

    async def dispatch(self, request: Request, call_next):
        # 只保护写接口：事件轮询与投影读取是只读高频请求，不应被限流误伤
        if request.method in SAFE_METHODS or request.url.path.startswith(
            SKIPPED_PREFIXES
        ):
            return await call_next(request)

        client = request.client.host if request.client else "unknown"
        allowed, retry_after = self.limiter.allow(client)
        if not allowed:
            retry_after_seconds = max(1, int(retry_after + 0.5))
            logger.warning(
                "stage=rate_limit client=%s path=%s retry_after=%s",
                client,
                request.url.path,
                retry_after_seconds,
            )
            return JSONResponse(
                status_code=429,
                content={"detail": "请求过于频繁，请稍后再试"},
                headers={"Retry-After": str(retry_after_seconds)},
            )
        return await call_next(request)
