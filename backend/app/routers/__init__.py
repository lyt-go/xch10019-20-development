"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import rescue, resource

# 移交专用路径（如 /api/rescue-handover/workbench）必须先于通用
# /api/{module}/{entry_id} 注册，否则会被动态路径截走。
ROUTERS = [rescue, resource]
