"""业务路由汇总。

谱系/交接显式路由必须排在通用资源路由之前：``/api/lineage``、``/api/handovers``
等单段路径 otherwise 会被 ``/api/{module}`` 动态路由吞掉并按未知模块 404。
"""
from app.routers import lineage, resource

ROUTERS = [lineage, resource]
