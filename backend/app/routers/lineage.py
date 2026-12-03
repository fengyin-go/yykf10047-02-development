"""谱系视图与标本领用交接接口。

这些显式路由注册在通用资源路由之前：``/api/lineage``、``/api/handovers``
等路径不会被 ``/api/{module}`` 动态路由抢先匹配。所有业务判断都在
``app.services.lineage.LineageService`` 中，路由层只做参数搬运与回执转换。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.services.lineage import LineageConflict, LineageError, lineage_service

router = APIRouter(prefix="/api", tags=["样本谱系与交接"])


async def _body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _query(request: Request) -> dict[str, str]:
    return {key: value for key, value in request.query_params.items() if value is not None}


def _error(exc: LineageError) -> JSONResponse:
    # 与通用动作接口一致：业务失败返回 200 + {ok:false}，便于前端统一读 ok。
    content: dict[str, Any] = {"ok": False, "message": exc.message, "code": exc.code}
    if exc.details is not None:
        content["details"] = exc.details
    status = 404 if exc.code == "NOT_FOUND" else 200
    return JSONResponse(status_code=status, content=content)


# ---------------------------------------------------------------- 谱系查询
@router.get("/lineage")
def get_lineage(request: Request) -> dict[str, Any]:
    """样本-标本双向谱系清单（支持按原采集号 / 简称 / 样本编号过滤）。"""
    return lineage_service.get_lineage(_query(request))


@router.get("/lineage/samples")
def lineage_samples(request: Request) -> dict[str, Any]:
    """样本 → 标本清单（每个样本分组内嵌其标本）。"""
    result = lineage_service.get_lineage(_query(request))
    return {
        "ok": True,
        "items": result["groups"],
        "total": result["total_samples"],
        "same_name_sources": result["same_name_sources"],
    }


@router.get("/lineage/specimens")
def lineage_specimens(request: Request) -> dict[str, Any]:
    """标本 → 来源样本清单（含每份标本制作时使用的样本编号快照）。"""
    return lineage_service.list_specimen_lineage(_query(request))


@router.get("/lineage/events")
def lineage_events(request: Request) -> dict[str, Any]:
    """谱系变更事件台账（改号 / 箱号更正 / 移位 / 交接 / 签收）。"""
    return lineage_service.list_events(_query(request))


@router.post("/lineage/specimens")
async def create_linked_specimens(request: Request) -> dict[str, Any]:
    """为指定样本登记一条或多条带谱系快照的标本。"""
    try:
        return lineage_service.create_specimens_linked(await _body(request))
    except LineageError as exc:
        return _error(exc)


# ---------------------------------------------------------------- 样本档案动作
@router.post("/sample/{sample_id}/correct-source")
async def correct_sample_source(sample_id: int, request: Request) -> dict[str, Any]:
    """改正来源号：必须带新号与换号原因，旧领件号留痕可查。"""
    try:
        return lineage_service.correct_sample_source(sample_id, await _body(request))
    except LineageError as exc:
        return _error(exc)


@router.post("/sample/{sample_id}/correct-box")
async def correct_sample_box(sample_id: int, request: Request) -> dict[str, Any]:
    """样本档案更正箱号，保留旧箱号与更正记录。"""
    try:
        return lineage_service.correct_sample_box(sample_id, await _body(request))
    except LineageError as exc:
        return _error(exc)


@router.post("/sample/{sample_id}/receipt")
async def record_receipt(sample_id: int, request: Request) -> dict[str, Any]:
    """样本经办人签收原件或提交补报，同步样本台账并快照当时来源。"""
    try:
        return lineage_service.record_receipt(sample_id, await _body(request))
    except LineageError as exc:
        return _error(exc)


@router.get("/sample/{sample_id}/ledger")
def sample_ledger(sample_id: int) -> dict[str, Any]:
    """单个样本的完整台账：档案变更、事件、交接、签收。"""
    try:
        return lineage_service.sample_ledger(sample_id)
    except LineageError as exc:
        return _error(exc)


@router.get("/sample/{sample_id}/handovers")
def sample_handovers(sample_id: int) -> dict[str, Any]:
    """样本页查询该样本对应的全部标本交接（幂等重试后仍只有一笔）。"""
    items = lineage_service.handovers_for_sample(sample_id)
    return {"ok": True, "items": items, "total": len(items)}


# ---------------------------------------------------------------- 标本动作
@router.post("/specimen/{specimen_id}/relocate")
async def relocate_specimen(specimen_id: int, request: Request) -> dict[str, Any]:
    """标本移位：更新位置/新收件人并记录去向。"""
    try:
        return lineage_service.relocate_specimen(specimen_id, await _body(request))
    except LineageError as exc:
        return _error(exc)


@router.post("/specimen/{specimen_id}/renumber")
async def renumber_specimen(specimen_id: int, request: Request) -> dict[str, Any]:
    """标本改号：保留旧编号、原因与改号后去向。"""
    try:
        return lineage_service.renumber_specimen(specimen_id, await _body(request))
    except LineageError as exc:
        return _error(exc)


@router.get("/specimen/{specimen_id}/trace")
def specimen_trace(specimen_id: int) -> dict[str, Any]:
    """单份标本的全链路追溯：当时样本编号、改号/移位、交接与当前去向。"""
    try:
        return lineage_service.specimen_trace(specimen_id)
    except LineageError as exc:
        return _error(exc)


# ---------------------------------------------------------------- 交接记录
@router.get("/handovers")
def list_handovers(request: Request) -> dict[str, Any]:
    """交接记录清单，可按 sample_id / specimen_id / idempotency_key 过滤。"""
    return lineage_service.list_handovers(_query(request))


@router.get("/handovers/{handover_id}")
def get_handover(handover_id: int) -> dict[str, Any]:
    handover = lineage_service.get_handover(handover_id)
    if handover is None:
        return JSONResponse(status_code=404, content={"ok": False, "message": f"交接记录 {handover_id} 不存在"})
    return {"ok": True, "handover": handover}


@router.post("/handovers")
async def create_handover(request: Request) -> dict[str, Any]:
    """提交交接（谱系勾选明细下发标本制作）。

    请求体建议携带 ``idempotency_key``（也支持 ``Idempotency-Key`` 请求头、
    ``request_id`` / ``client_token`` / ``幂等键`` 等别名）；相同键的重复提交
    只返回原记录。选中标本归属变化时返回 ``ok=false, code=OWNERSHIP_CHANGED``
    且不产生交接。
    """
    body = await _body(request)
    key_fields = ("idempotency_key", "idempotencyKey", "request_id", "client_token", "幂等键", "提交键")
    if not any(str(body.get(key) or "").strip() for key in key_fields):
        header_key = request.headers.get("idempotency-key")
        if header_key:
            body["idempotency_key"] = header_key.strip()
    try:
        return lineage_service.create_handover(body)
    except LineageConflict as exc:
        return _error(exc)
    except LineageError as exc:
        return _error(exc)


# 语义化别名：谱系“下发”入口、单数资源名，以及按样本/标本前缀的动作路径。
router.add_api_route("/lineage/dispatch", create_handover, methods=["POST"], tags=["样本谱系与交接"])
router.add_api_route("/lineage/handover", create_handover, methods=["POST"], tags=["样本谱系与交接"])
router.add_api_route("/handover", create_handover, methods=["POST"], tags=["样本谱系与交接"])
router.add_api_route("/handover", list_handovers, methods=["GET"], tags=["样本谱系与交接"])
router.add_api_route("/sample/lineage", get_lineage, methods=["GET"], tags=["样本谱系与交接"])
router.add_api_route("/specimen/lineage", lineage_specimens, methods=["GET"], tags=["样本谱系与交接"])
router.add_api_route("/sample/{sample_id}/handover", create_handover, methods=["POST"], tags=["样本谱系与交接"])
router.add_api_route("/sample/{sample_id}/renumber-source", correct_sample_source, methods=["POST"], tags=["样本谱系与交接"])
router.add_api_route("/specimen/{specimen_id}/move", relocate_specimen, methods=["POST"], tags=["样本谱系与交接"])


@router.post("/handovers/{handover_id}/callback")
async def handover_callback(handover_id: int, request: Request) -> dict[str, Any]:
    """标本制作侧交接回包（重复回包幂等）。"""
    try:
        return lineage_service.ack_handover(handover_id, await _body(request))
    except LineageError as exc:
        return _error(exc)
