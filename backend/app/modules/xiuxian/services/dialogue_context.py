"""统一 NPC 对话上下文装配：按说话人裁剪世界快照、自身状态与历史。

设计目标（所有 NPC 共用，不按角色写分支）：
- 场景事实只由 `resolve_scene_state` 推导一次（地点、门/屋内状态、在场人物、公开局势）；
- 每个 NPC 只拿到自己的身份关系、动态目标、定性情绪与公开历史，不注入其他 NPC 的私有状态；
- 公开场景事件从 `world_events` 白名单读取，避免内部/私密事件进入叙事上下文；
- 保留 `stage_label` / `known_facts` 顶层键供现有诊断与测试使用，提示词渲染器不输出 `known_facts`。
"""

from __future__ import annotations

from typing import Any

from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_story
from app.modules.xiuxian.services.ego_service import context_block as ego_context_block
from app.modules.xiuxian.services.llm_narrator import attitude_label

SCENE_EVENT_TYPES = frozenset(
    {
        "zhaotu_escalate",
        "zhaotu_warning",
        "suwan_state",
        "suwan_strike",
        "shibo_stance",
        "face_slap",
        "thug_event",
        "npc_death",
    }
)
SCENE_EVENT_MAX_CHARS = 600
SCENE_EVENT_READ_LIMIT = 200
INSIDE_STAGES = frozenset({"degrade_and_take", "violent_force", "vendetta"})
DOOR_BROKEN_STAGES = frozenset({"degrade_and_take", "violent_force", "vendetta"})

DEFAULT_LOCATION_DESCRIPTIONS = {
    "home": "破旧土屋",
    "village_entrance": "村口",
    "butcher_shop": "赵屠肉铺",
}


def _trim_tail(lines: list[str], max_chars: int) -> list[str]:
    kept: list[str] = []
    total = 0
    for line in reversed(lines):
        if kept and total + len(line) > max_chars:
            break
        kept.append(line)
        total += len(line)
    return list(reversed(kept))


def _location_map(config: dict) -> dict[str, dict]:
    return {str(item.get("id")): item for item in config.get("locations", [])}


def _npc_entry(
    repository: XiuxianRepository,
    npc_id: str,
    where: str,
    state: str,
) -> dict[str, Any] | None:
    npc = repository.get_npc(npc_id)
    if npc is None or npc.status != "alive":
        return None
    return {"name": npc.name, "where": where, "state": state}


def resolve_scene_state(
    repository: XiuxianRepository,
    player_id: str,
    config: dict | None = None,
) -> dict[str, Any]:
    """推导当前玩家所处场景的公开事实，所有 NPC 共用。"""
    config = config or load_story()
    story = repository.get_story_player(player_id) or {
        "location": "home",
        "flags": {},
        "known_facts": [],
    }
    world = repository.get_story_npc("__world__") or {}
    z = repository.get_story_npc("npc_zhaotu") or dict(config["zhaotu"]["initial"])
    s = repository.get_story_npc("npc_suwan") or dict(config["suwan"]["initial"])
    z_npc = repository.get_npc("npc_zhaotu")
    z_alive = z_npc is not None and z_npc.status == "alive"
    s_npc = repository.get_npc("npc_suwan")
    s_alive = s_npc is not None and s_npc.status == "alive"

    location_id = str(story.get("location") or "home")
    locations = _location_map(config)
    loc = locations.get(location_id, {"name": DEFAULT_LOCATION_DESCRIPTIONS.get(location_id, location_id), "description": ""})
    stage = str(z.get("stage", "debt_collection")) if z_alive else "dead_or_retreat"
    flags = story.get("flags") or {}
    door_broken = bool(
        flags.get("door_broken")
        or world.get("home_taken")
        or location_id == "home"
        and stage in DOOR_BROKEN_STAGES
    )
    if not z_alive:
        zhaotu_zone = "dead"
    elif location_id != "home":
        zhaotu_zone = "elsewhere"
    elif door_broken:
        zhaotu_zone = "inside"
    else:
        zhaotu_zone = "outside"

    people: list[dict[str, Any]] = []
    suwan_status = str(world.get("suwan_status") or "")
    if location_id == "home" and s_alive and suwan_status not in ("captured", "fled"):
        fear = int(s.get("fear", 0))
        people.append({"name": (s_npc.name if s_npc else "苏晚"), "where": "屋里", "state": "惊惧强撑" if fear >= 70 else "神色紧绷"})
    if location_id == "home" and z_alive and zhaotu_zone in ("outside", "inside"):
        z_name = z_npc.name if z_npc else "赵屠"
        state = str(config["zhaotu"]["stage_labels"].get(stage, "") or "堵门讨债")
        people.append({"name": z_name, "where": "屋里" if zhaotu_zone == "inside" else "门外", "state": state})
        for thug_id in ("npc_zhaoda", "npc_zhaoer"):
            entry = _npc_entry(
                repository,
                thug_id,
                "屋里" if zhaotu_zone == "inside" else "门外",
                "跟着赵屠",
            )
            if entry is not None:
                people.append(entry)
    elif location_id == "butcher_shop":
        for thug_id in ("npc_zhaoda", "npc_zhaoer"):
            entry = _npc_entry(repository, thug_id, "肉铺门口", "在门口晃悠")
            if entry is not None:
                people.append(entry)
    elif location_id == "village_entrance":
        sh = repository.get_story_npc("npc_shibo") or dict(config["shibo"]["initial"])
        shibo_entry = _npc_entry(
            repository,
            "npc_shibo",
            "村口",
            str(config["shibo"].get("stance_labels", {}).get(sh.get("stance", "neutral"), "守村巡夜")),
        )
        if shibo_entry is not None:
            people.append(shibo_entry)

    if location_id == "home":
        if zhaotu_zone == "dead":
            situation = "赵屠已经不在，屋里的压迫暂时散去。"
        elif zhaotu_zone == "inside":
            situation = "赵屠已经破门闯进屋里，赵大赵二在旁，逼陈平当场表态。"
        elif zhaotu_zone == "outside":
            label = str(config["zhaotu"]["stage_labels"].get(stage, "堵门讨债"))
            situation = f"{label}，赵屠带人堵在门外。"
        else:
            situation = "土屋里气氛紧绷。"
    else:
        situation = str(loc.get("description") or DEFAULT_LOCATION_DESCRIPTIONS.get(location_id, location_id))

    known_fact_labels: list[str] = []
    known = set(story.get("known_facts") or [])
    for fact in config.get("facts", []):
        if fact.get("key") in known:
            known_fact_labels.append(str(fact.get("label", fact.get("key"))))

    return {
        "location_id": location_id,
        "location": str(loc.get("name") or DEFAULT_LOCATION_DESCRIPTIONS.get(location_id, location_id)),
        "door_broken": door_broken,
        "zhaotu_zone": zhaotu_zone,
        "people": people,
        "situation": situation,
        "stage": stage,
        "stage_label": str(config["zhaotu"]["stage_labels"].get(stage, "")),
        "ending": story.get("ending"),
        "known_facts": known_fact_labels,
    }


def build_scene_event_lines(
    repository: XiuxianRepository,
    player_id: str,
    limit: int = 8,
) -> list[str]:
    """读取最近公开叙事事件文本，供所有 NPC 的连续场景记忆使用。"""
    latest = repository.latest_event_id() or 0
    if latest <= 0:
        return []
    events = repository.list_events(before=latest + 1, limit=SCENE_EVENT_READ_LIMIT, player_id=player_id)
    texts: list[str] = []
    seen: set[str] = set()
    for event in reversed(events):
        if event.type not in SCENE_EVENT_TYPES:
            continue
        text = str((event.payload or {}).get("text") or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        texts.append(text)
    texts.reverse()
    if limit > 0:
        texts = texts[-limit:]
    return _trim_tail(texts, SCENE_EVENT_MAX_CHARS)


def _relation_to_player(npc) -> str:
    profile = getattr(npc, "profile", None) or {}
    relation = str(profile.get("relation_to_player") or "").strip()
    if relation:
        return relation
    role = str(getattr(npc, "role", "") or "").strip()
    return f"你是{role}；你认得眼前的人。" if role else "你认得眼前的人。"


def build_dialogue_context(
    repository: XiuxianRepository,
    player_id: str,
    npc_id: str,
    *,
    story_service=None,
    action_result=None,
) -> dict[str, Any]:
    """装配一次对话的完整结构化上下文（speaker/player/scene/speaker_state/history）。"""
    npc = repository.get_npc(npc_id)
    if npc is None:
        raise ValueError(f"未知 NPC：{npc_id}")
    player = repository.get_player(player_id)
    relation = repository.get_relation(player_id, npc_id)
    config = load_story()
    scene = resolve_scene_state(repository, player_id, config)
    ego_block = ego_context_block(repository, player_id)

    present = any(person.get("name") == npc.name and person.get("where") != "不在场" for person in scene["people"])
    where = next(
        (str(person.get("where")) for person in scene["people"] if person.get("name") == npc.name),
        "不在玩家眼前",
    )
    attitude = attitude_label(relation.value)
    goal = npc.current_goal or ""
    mood = attitude
    if story_service is not None:
        try:
            worry = story_service.main_worry(npc_id)
            if isinstance(worry, dict) and worry.get("title"):
                goal = str(worry["title"])
        except Exception:  # noqa: BLE001 - 上下文装配失败不应阻断对话
            pass
        try:
            mood = story_service.inspect_mood(npc_id) or attitude
        except Exception:  # noqa: BLE001
            pass

    history = {
        "scene_events": build_scene_event_lines(repository, player_id),
        "last_summary": str((npc.last_dialogue or {}).get(player_id, "") or ""),
    }
    if action_result is not None:
        result_text = str(getattr(action_result, "rule_text", "") or "")
        if result_text:
            history["current_action"] = result_text

    return {
        "speaker": {
            "npc_id": npc_id,
            "name": npc.name,
            "role": npc.role,
            "realm": getattr(npc, "realm", "") or "",
            "personality": npc.personality or "",
            "relation_to_player": _relation_to_player(npc),
            "present": present,
            "where": where,
        },
        "player": {
            "name": player.name if player is not None else "陈平",
            "identity": "魂穿者（NPC 只看到原主陈平，不知道魂穿）",
            "location": scene["location"],
            "identity_doubt": bool(
                action_result is not None
                and str(getattr(action_result, "intent", "")) == "identity_doubt"
            ),
            "ego": {
                "name": ego_block["ego_name"],
                "past_life": ego_block["past_life"],
                "personality": ego_block["personality"],
                "golden_finger": ego_block["golden_finger"],
                "profession_hint": ego_block["dialogue_hint"],
            },
            "deviation": ego_block["deviation"],
            "deviation_band": ego_block["deviation_band"],
        },
        "scene": {
            "location_id": scene["location_id"],
            "location": scene["location"],
            "door_broken": scene["door_broken"],
            "zhaotu_zone": scene["zhaotu_zone"],
            "people": scene["people"],
            "situation": scene["situation"],
            "stage": scene["stage"],
            "stage_label": scene["stage_label"],
        },
        "speaker_state": {
            "goal": goal,
            "attitude": attitude,
            "mood": mood,
        },
        "history": history,
        "stage": scene["stage"],
        "stage_label": scene["stage_label"],
        "ending": scene.get("ending"),
        "known_facts": scene["known_facts"],
    }
