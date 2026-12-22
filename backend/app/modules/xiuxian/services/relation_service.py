"""关系值规则：基于关键词计算 relation_delta，裁剪到 0–100 并映射态度。

规则完全由代码计算，不调用 LLM；态度标签沿用 llm_narrator.attitude_label。
"""

from __future__ import annotations

from app.modules.xiuxian.models.xiuxian import Relation
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.llm_narrator import attitude_label

POSITIVE_KEYWORDS = (
    "谢谢", "感谢", "多谢", "帮助", "帮了", "劳驾", "麻烦你",
    "礼物", "赠", "送给", "多谢你",
)

NEGATIVE_KEYWORDS = (
    "骂", "辱骂", "滚", "威胁", "废物", "滚开", "闭嘴",
    "欺", "欺负", "侮辱",
)

POSITIVE_DELTA = 2
NEGATIVE_DELTA = -3

MIN_VALUE = 0
MAX_VALUE = 100


def _count_matches(text: str, keywords: tuple[str, ...]) -> int:
    """按最长优先匹配，命中后从文本中剔除，避免「滚开」同时命中「滚」重复计分。"""
    remaining = text
    count = 0
    for keyword in sorted(keywords, key=len, reverse=True):
        hits = remaining.count(keyword)
        if hits:
            count += hits
            remaining = remaining.replace(keyword, "\x00")
    return count


def compute_relation_delta(message: str) -> int:
    """按关键词计算关系变化量，正负关键词可同时生效。"""
    text = message or ""
    positive = _count_matches(text, POSITIVE_KEYWORDS)
    negative = _count_matches(text, NEGATIVE_KEYWORDS)
    return positive * POSITIVE_DELTA + negative * NEGATIVE_DELTA


def clamp_value(value: int) -> int:
    return max(MIN_VALUE, min(MAX_VALUE, value))


class RelationService:
    """关系领域服务：读取、按规则增量、落库并维护态度标签。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository

    def get_relation(self, player_id: str, npc_id: str) -> Relation:
        return self.repository.get_relation(player_id, npc_id)

    def apply_delta(self, player_id: str, npc_id: str, delta: int) -> Relation:
        """按增量更新关系值（裁剪到 0–100），写入态度标签并返回更新后的关系。

        读-改-写放在同一写事务内，避免并发对话基于旧值互相覆盖。
        """
        with self.repository.transaction():
            relation = self.repository.get_relation(player_id, npc_id)
            new_value = clamp_value(relation.value + delta)
            relation.value = new_value
            relation.tags = [attitude_label(new_value)]
            self.repository.save_relation(relation)
        return relation
