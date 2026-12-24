"""原我（灵魂）档案服务：身魂分离的轻量身份卡。

边界：
- 原我档案只作叙事锚点与认知层，不改任何世界数值、关系、掉落与结局判定；
- 数据独立存 player_ego 表，按 player_id 隔离，与 players/story_players 分离；
- 跳过建卡等价于以 story.json.ego.default 入库并标记 skipped=True；
- 本轮仅开放魂穿陈平（soul_possess），其余进入方式一律拒绝。
"""

from __future__ import annotations

from app.modules.xiuxian.dto.xiuxian_dto import (
    EgoOptionDTO,
    EgoOptionsDTO,
    EgoProfileDTO,
    EgoUpdateRequestDTO,
    EgoViewDTO,
)
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_story

MAX_EGO_NAME = 12
MAX_PAST_LIFE = 20
MAX_PERSONALITY = 20
MAX_GOLDEN_FINGER = 20
MAX_EXTRA = 60

FIELD_LIMITS = (
    ("ego_name", "原我姓名", MAX_EGO_NAME),
    ("past_life", "前世身份", MAX_PAST_LIFE),
    ("personality", "性格倾向", MAX_PERSONALITY),
    ("golden_finger", "金手指", MAX_GOLDEN_FINGER),
    ("extra", "补充", MAX_EXTRA),
)

DEVOLUTION_LOW = 30
DEVIATION_MID = 60


class EgoError(ValueError):
    """原我档案校验失败（字段超长 / 进入方式未开放）。"""


def _clean(value: str) -> str:
    return " ".join(str(value or "").split())


def _ego_config() -> dict:
    return load_story()["ego"]


def _default_profile() -> dict:
    default = _ego_config()["default"]
    return {
        "ego_name": str(default["ego_name"]),
        "past_life": str(default["past_life"]),
        "personality": str(default["personality"]),
        "golden_finger": str(default["golden_finger"]),
    }


def profession_for(ego: dict | None) -> dict:
    """按前世身份命中职业认知钩子，未命中返回 other。"""
    professions = _ego_config()["professions"]
    past_life = _clean((ego or {}).get("past_life", ""))
    if past_life:
        for profession in professions:
            if any(alias and alias in past_life for alias in profession.get("aliases", [])):
                return profession
    for profession in professions:
        if profession.get("key") == "other":
            return profession
    return professions[-1]


def deviation_band(deviation: int) -> str:
    value = int(deviation or 0)
    if value < DEVOLUTION_LOW:
        return "低"
    if value < DEVIATION_MID:
        return "中"
    return "高"


def context_block(repository: XiuxianRepository, player_id: str) -> dict:
    """供对话上下文复用的原我摘要（无档案用默认原我兜底）。"""
    ego = repository.get_player_ego(player_id)
    base = _default_profile()
    if ego is not None:
        base.update(
            {
                "ego_name": ego.get("ego_name") or base["ego_name"],
                "past_life": ego.get("past_life") or base["past_life"],
                "personality": ego.get("personality") or base["personality"],
                "golden_finger": ego.get("golden_finger") or base["golden_finger"],
            }
        )
    profession = profession_for(base)
    story = repository.get_story_player(player_id) or {}
    deviation = int(story.get("deviation", 0) or 0)
    return {
        "ego_name": base["ego_name"],
        "past_life": base["past_life"],
        "personality": base["personality"],
        "golden_finger": base["golden_finger"],
        "profession_key": str(profession.get("key", "other")),
        "look_line": str(profession.get("look_line", "")),
        "dialogue_hint": str(profession.get("dialogue_hint", "")),
        "deviation": deviation,
        "deviation_band": deviation_band(deviation),
    }


class EgoService:
    """原我档案读写：首次建卡、跳过默认、选项下发。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository

    def options(self) -> EgoOptionsDTO:
        config = _ego_config()
        return EgoOptionsDTO(
            entry_modes=[
                EgoOptionDTO(
                    key=str(mode["key"]),
                    label=str(mode["label"]),
                    enabled=bool(mode.get("enabled", True)),
                )
                for mode in config["entry_modes"]
            ],
            professions=[
                EgoOptionDTO(key=str(item["key"]), label=str(item["label"]))
                for item in config["professions"]
            ],
            personalities=[str(item) for item in config["personalities"]],
            golden_fingers=[str(item) for item in config["golden_fingers"]],
        )

    def get_view(self, player_id: str) -> EgoViewDTO | None:
        if self.repository.get_player(player_id) is None:
            return None
        ego = self.repository.get_player_ego(player_id)
        profile = (
            EgoProfileDTO(
                ego_name=ego["ego_name"],
                past_life=ego["past_life"],
                personality=ego["personality"],
                golden_finger=ego["golden_finger"],
                entry_mode=ego["entry_mode"],
                extra=ego["extra"],
                skipped=bool(ego["skipped"]),
            )
            if ego is not None
            else None
        )
        return EgoViewDTO(
            player_id=player_id, profile=profile, options=self.options()
        )

    def save_profile(
        self, player_id: str, payload: EgoUpdateRequestDTO
    ) -> EgoViewDTO:
        if self.repository.get_player(player_id) is None:
            raise KeyError(player_id)
        entry_mode = _clean(payload.entry_mode) or "soul_possess"
        if entry_mode != "soul_possess":
            raise EgoError("身穿新角色将在后续开放，本轮先以魂穿陈平进入")
        cleaned: dict[str, str] = {}
        for field, label, limit in FIELD_LIMITS:
            value = _clean(getattr(payload, field, ""))
            if len(value) > limit:
                raise EgoError(f"{label}最多 {limit} 个字")
            cleaned[field] = value
        defaults = _default_profile()
        core_empty = all(
            not cleaned[field]
            for field in ("ego_name", "past_life", "personality", "golden_finger")
        )
        skipped = bool(payload.skip) or core_empty
        if skipped:
            profile = dict(defaults)
        else:
            profile = {
                field: cleaned[field] or defaults[field]
                for field in ("ego_name", "past_life", "personality", "golden_finger")
            }
        self.repository.save_player_ego(
            player_id,
            {
                **profile,
                "entry_mode": entry_mode,
                "extra": "" if skipped else cleaned["extra"],
                "skipped": skipped,
            },
        )
        view = self.get_view(player_id)
        if view is None:  # pragma: no cover - 已校验玩家存在
            raise KeyError(player_id)
        return view
