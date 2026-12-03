"""标本制作领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

标本记录在通用登记后会通过谱系服务补全来源快照（来源样本 ID、制作当时使用的
样本编号、简称、原采集号等），保证即使样本之后改号/更正箱号，每份标本仍能
回查“当时使用的样本编号”。移位、标本改号也可经统一动作入口分派到谱系服务。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class SpecimenService(BaseModuleService):
    MODULE = "specimen"
    ENTITY = "标本制作"
    OPERATION_TERM = "标本确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "标本编号",
        "来源样本",
        "来源样本ID",
        "当时样本编号",
        "简称",
        "原采集号",
        "来源号",
        "制作方法",
        "保存位置",
        "当前收件人",
        "归属人",
        "交接状态",
        "负责人",
        "附注",
    ]
    REQUIRED_FIELDS = ["标本编号", "来源样本", "制作方法"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"标本确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    LINEAGE_ACTIONS = {
        "移位": "relocate",
        "标本移位": "relocate",
        "办理移位": "relocate",
        "标本改号": "renumber",
        "改号": "renumber",
    }

    def after_create(self, entry: dict[str, Any]) -> None:
        # 延迟导入避免服务包初始化顺序上的循环依赖。
        from app.services.lineage import lineage_service

        lineage_service.enrich_specimen_on_create(entry)

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        action = (action or "").strip()
        kind = self.LINEAGE_ACTIONS.get(action)
        if kind is not None:
            from app.services.lineage import LineageError, lineage_service

            payload = dict(values or {})
            if remark and not payload.get("移位原因") and not payload.get("改号原因"):
                payload["移位原因" if kind == "relocate" else "改号原因"] = remark
            try:
                if kind == "relocate":
                    result = lineage_service.relocate_specimen(entry_id, payload)
                else:
                    result = lineage_service.renumber_specimen(entry_id, payload)
            except LineageError as exc:
                return None, exc.message
            return result.get("specimen") or result.get("entry") or {}, result.get("message", f"{self.ENTITY}动作已完成")
        return super().run_action(entry_id, action, values, remark)
