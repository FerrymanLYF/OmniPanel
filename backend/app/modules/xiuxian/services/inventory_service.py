"""背包服务：物品获取、使用、丢弃与内容同步。

规则（docs/项目整体排期表.md M3-04）：
- 物品定义来自 content/items.json，落库到 items 表作为运行时权威；
- 数量恒为非负整数，扣减到 0 即删除条目；
- 使用效果（回血等）一律由后端结算并落库，前端只渲染结果；
- 所有变化写 inventory_gain / inventory_use / inventory_drop 事件。
"""

from __future__ import annotations

from app.modules.xiuxian.models.xiuxian import InventoryEntry, Item
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_items, load_player


class InventoryError(ValueError):
    """背包规则违规（物品不存在、数量非法、不可使用等）。"""


class InventoryService:
    """背包领域服务：所有数量变化都在服务端校验后落库。"""

    def __init__(self, repository: XiuxianRepository, events=None) -> None:
        self.repository = repository
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events

    # ------------------------------------------------------------------ 内容与种子
    def sync_content(self) -> int:
        """把 content/items.json 同步到 items 表，返回同步条数。"""
        entries = load_items()
        for entry in entries:
            self.repository.upsert_item(
                Item(
                    id=entry["id"],
                    name=entry["name"],
                    kind=entry.get("kind", "misc"),
                    description=entry.get("description", ""),
                    stackable=bool(entry.get("stackable", True)),
                    effect=entry.get("effect", {}),
                )
            )
        return len(entries)

    def ensure_seed(self, player_id: str = "player_default") -> None:
        """按 player.json 的 initial_inventory 发放初始物品；已有背包则不动，保证幂等。"""
        if self.repository.list_inventory(player_id):
            return
        config = load_player()
        for row in config.get("initial_inventory", []) or []:
            self.grant(
                player_id,
                str(row["item_id"]),
                int(row.get("quantity", 1)),
                silent=True,
            )

    # ------------------------------------------------------------------ 查询
    def view(self, player_id: str) -> dict | None:
        """背包聚合视图：气血、灵石与物品列表；玩家不存在返回 None。"""
        player = self.repository.get_player(player_id)
        if player is None:
            return None
        return {
            "player_id": player.id,
            "hp": player.hp,
            "max_hp": player.max_hp,
            "spirit_stones": player.spirit_stones,
            "items": self.list_items(player_id) or [],
        }

    def list_items(self, player_id: str) -> list[dict] | None:
        """返回玩家背包明细（物品定义 + 数量）；玩家不存在返回 None。"""
        player = self.repository.get_player(player_id)
        if player is None:
            return None
        entries = self.repository.list_inventory(player_id)
        result: list[dict] = []
        for entry in entries:
            item = self.repository.get_item(entry.item_id)
            if item is None:
                continue
            result.append(
                {
                    "item_id": item.id,
                    "name": item.name,
                    "kind": item.kind,
                    "description": item.description,
                    "quantity": entry.quantity,
                    "effect": item.effect,
                }
            )
        return result

    # ------------------------------------------------------------------ 变更
    def grant(
        self,
        player_id: str,
        item_id: str,
        quantity: int = 1,
        silent: bool = False,
    ) -> InventoryEntry:
        """发放物品；不可叠加物品最多持有 1 件。读-改-写同事务，避免并发丢写。"""
        if quantity <= 0:
            raise InventoryError("数量必须为正整数")
        item = self.repository.get_item(item_id)
        if item is None:
            raise InventoryError(f"物品不存在：{item_id}")
        if self.repository.get_player(player_id) is None:
            raise InventoryError("玩家不存在")

        with self.repository.transaction():
            entry = self.repository.get_inventory_entry(player_id, item_id)
            current = entry.quantity if entry else 0
            new_quantity = current + quantity
            if not item.stackable and new_quantity > 1:
                raise InventoryError(f"{item.name} 不可叠加")

            saved = InventoryEntry(
                player_id=player_id, item_id=item_id, quantity=new_quantity
            )
            self.repository.save_inventory_entry(saved)
            if not silent:
                self.events.emit(
                    "inventory_gain",
                    {
                        "player_id": player_id,
                        "item_id": item_id,
                        "name": item.name,
                        "quantity": quantity,
                        "total": new_quantity,
                    },
                    player_id=player_id,
                )
        return saved

    def use(self, player_id: str, item_id: str, quantity: int = 1) -> dict | None:
        """使用物品并结算效果；玩家不存在返回 None，规则违规抛 InventoryError。"""
        if quantity <= 0:
            raise InventoryError("数量必须为正整数")
        player = self.repository.get_player(player_id)
        if player is None:
            return None
        item = self.repository.get_item(item_id)
        if item is None:
            raise InventoryError(f"物品不存在：{item_id}")

        with self.repository.transaction():
            player = self.repository.get_player(player_id)
            if player is None:
                return None
            entry = self.repository.get_inventory_entry(player_id, item_id)
            if entry is None or entry.quantity < quantity:
                raise InventoryError("背包数量不足")
            if item.kind != "consumable":
                raise InventoryError(f"{item.name} 不可使用")

            effect_type = str(item.effect.get("type", ""))
            value = int(item.effect.get("value", 0))
            if effect_type == "heal":
                player.hp = min(player.max_hp, player.hp + value * quantity)
                message = f"{item.name} 生效，气血恢复 {value * quantity} 点"
            elif effect_type == "buff":
                for _ in range(quantity):
                    player.conditions.append(
                        {"type": "buff", "name": item.name, "value": str(value)}
                    )
                message = f"{item.name} 生效，获得增益状态"
            else:
                raise InventoryError(f"{item.name} 暂无可结算效果")

            remaining = entry.quantity - quantity
            self.repository.save_inventory_entry(
                InventoryEntry(
                    player_id=player_id, item_id=item_id, quantity=remaining
                )
            )
            self.repository.save_player(player)
            self.events.emit(
                "inventory_use",
                {
                    "player_id": player_id,
                    "item_id": item_id,
                    "quantity": quantity,
                    "effect": effect_type,
                    "hp": player.hp,
                },
                player_id=player_id,
            )
        return {
            "ok": True,
            "hp": player.hp,
            "max_hp": player.max_hp,
            "remaining": remaining,
            "message": message,
        }

    def drop(self, player_id: str, item_id: str, quantity: int = 1) -> dict | None:
        """丢弃物品；数量不足时拒绝，扣到 0 自动清理条目。"""
        if quantity <= 0:
            raise InventoryError("数量必须为正整数")
        if self.repository.get_player(player_id) is None:
            return None

        with self.repository.transaction():
            entry = self.repository.get_inventory_entry(player_id, item_id)
            if entry is None or entry.quantity < quantity:
                raise InventoryError("背包数量不足")

            remaining = entry.quantity - quantity
            self.repository.save_inventory_entry(
                InventoryEntry(
                    player_id=player_id, item_id=item_id, quantity=remaining
                )
            )
            self.events.emit(
                "inventory_drop",
                {
                    "player_id": player_id,
                    "item_id": item_id,
                    "quantity": quantity,
                    "remaining": remaining,
                },
                player_id=player_id,
            )
        return {"ok": True, "remaining": remaining}
