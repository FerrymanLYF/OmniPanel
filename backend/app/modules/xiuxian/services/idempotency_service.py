"""写接口幂等：同一 Idempotency-Key 重复提交只执行一次，后续直接回放首次结果。

规则（docs/项目整体排期表.md M5-05）：
- 幂等键由客户端生成（前端每次用户操作一个 uuid），同一键 + 同一操作 + 同一玩家才回放；
- 键被其他玩家或其他操作复用视为冲突（409），防止跨玩家套用结果；
- 键长度、字符集做边界校验，避免超长键撑大索引；
- 本层只负责「执行一次 + 回放」，具体副作用仍由各领域服务在自己的事务内完成。
"""

from __future__ import annotations

import logging

from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository

logger = logging.getLogger("app.xiuxian.idempotency")

MAX_KEY_LENGTH = 64
ALLOWED_KEY_CHARS = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_."
)


class IdempotencyError(ValueError):
    """幂等键非法（空串以外的格式问题）。"""


class IdempotencyConflict(IdempotencyError):
    """幂等键已被其他操作或玩家占用。"""


class IdempotencyService:
    """幂等执行器：命中历史键直接回放响应，否则执行并落库。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository

    def execute(self, key: str | None, scope: str, player_id: str, handler):
        """返回 (响应, 是否回放)。handler 的返回值需为 dict 或 Pydantic 模型。"""
        key = (key or "").strip()
        if not key:
            return self._as_dict(handler()), False
        self._validate(key)

        existing = self.repository.get_idempotent(key)
        if existing is not None:
            self._ensure_owner(existing, scope, player_id)
            logger.info(
                "stage=idempotency replay scope=%s player=%s", scope, player_id
            )
            return existing["response"], True

        payload = self._as_dict(handler())
        self.repository.save_idempotent(key, scope, player_id, payload)

        stored = self.repository.get_idempotent(key)
        if stored is not None:
            self._ensure_owner(stored, scope, player_id)
        return payload, False

    def _validate(self, key: str) -> None:
        if len(key) > MAX_KEY_LENGTH:
            raise IdempotencyError(f"幂等键不得超过 {MAX_KEY_LENGTH} 个字符")
        if not set(key) <= ALLOWED_KEY_CHARS:
            raise IdempotencyError("幂等键只能包含字母、数字、点、下划线与连字符")

    @staticmethod
    def _ensure_owner(existing: dict, scope: str, player_id: str) -> None:
        if existing["scope"] != scope or existing["player_id"] != player_id:
            raise IdempotencyConflict("幂等键已被其他操作占用")

    @staticmethod
    def _as_dict(result):
        if hasattr(result, "model_dump"):
            return result.model_dump()
        return result
