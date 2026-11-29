"""赛道/障碍物/检查点文件解析（三期竞速）。

纯逻辑模块：仅标准库 + glm，不 import 渲染/UI/pybullet（依赖方向约定同
scene_loader）。坐标约定（docs/specs/2026-11-29-race-mode-design.md §3）：
track config 的 pos/takeoff/toward 一律按渲染系（Y-up，与 OBJ 同视角）解读，
四元数 (w,x,y,z)；本模块统一基变换到 bullet Z-up 系：pos (x,-z,y)、四元数
C⁻¹·q·C（C 与 physics/world.py 的 _C 同构，就地重定义避免引入 pybullet）。
"""
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import glm

log = logging.getLogger(__name__)

# Y-up(render) → Z-up(bullet) 基变换（与 physics/world.py 的 _C 同构）
_C = glm.quat(glm.mat3(1, 0, 0, 0, 0, -1, 0, 1, 0))
_C_INV = glm.inverse(_C)


def pos_render_to_bullet(p) -> tuple:
    """渲染系 (x,y,z) → bullet (x,-z,y)"""
    return (float(p[0]), -float(p[2]), float(p[1]))


def quat_render_to_bullet(q) -> glm.quat:
    """(w,x,y,z) 序四元数基变换：q_b = C⁻¹·q·C"""
    g = q if isinstance(q, glm.quat) else glm.quat(
        float(q[0]), float(q[1]), float(q[2]), float(q[3]))
    return _C_INV * g * _C


@dataclass
class CheckpointDef:
    """barrier/checkpoint/{id}.json 解析产物"""
    id: str
    name: str
    shape: list          # [(x, y), ...] 局部平面顶点（未乘 size）


@dataclass
class BarrierModelDef:
    """barrier/models/{id}/config.json 解析产物"""
    id: str
    name: str
    dir: Path
    model: str           # OBJ 主模型文件名（目录内）
    holder: dict         # {材质替换选项名: 可替换的原贴图文件名}


@dataclass
class CheckpointGeom:
    """赛道内一个检查点的世界几何（bullet 系，race 消费）+ 渲染锚点"""
    cp_id: str
    name: str
    origin_b: tuple      # 平面锚点（=pos，形状局部原点——用户裁定）
    normal_b: tuple      # 局部 +Z 旋转后的世界法线（正向穿越 = −Z 侧→+Z 侧）
    verts_b: list        # 多边形世界顶点（shape×size→旋转→平移→bullet）
    center_r: tuple      # 渲染系包围盒中心（HUD marker 投影用）


def load_checkpoint_def(cid: str, barrier_root="barrier") -> CheckpointDef:
    """读 barrier/checkpoint/{cid}.json；非法直接抛（list_tracks 逐条兜底）"""
    path = Path(barrier_root) / "checkpoint" / f"{cid}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    name = str(data["name"])
    flat = [float(v) for v in data["shape"]]
    if len(flat) < 6 or len(flat) % 2:
        raise ValueError(f"检查点 shape 需要 ≥3 个顶点且分量成对: {path}")
    shape = [(flat[i], flat[i + 1]) for i in range(0, len(flat), 2)]
    return CheckpointDef(id=cid, name=name, shape=shape)


def load_barrier_model(mid: str, barrier_root="barrier") -> BarrierModelDef:
    """读 barrier/models/{mid}/config.json；模型文件缺失抛"""
    d = Path(barrier_root) / "models" / mid
    data = json.loads((d / "config.json").read_text(encoding="utf-8"))
    model = str(data["model"])
    if not (d / model).exists():
        raise FileNotFoundError(f"障碍物模型文件不存在: {d / model}")
    holder = {str(k): str(v) for k, v in dict(data.get("holder", {})).items()}
    return BarrierModelDef(id=mid, name=str(data["name"]), dir=d,
                           model=model, holder=holder)


def build_checkpoint_geom(entry: dict, cp_def: CheckpointDef) -> CheckpointGeom:
    """track config 的 checkpoint 条目 + 检查点模板 → 世界几何。

    pos=形状局部原点（用户裁定）；size 二分量乘 shape 的 x/y（缺省 1）；
    toward 缺省单位四元数。顶点局部 (vx,vy,0) → toward 旋转 → +pos（渲染系）
    → 基变换 bullet。center_r 取 shape×size 包围盒中心（marker 投影锚点）。
    """
    pos = [float(v) for v in entry["pos"]]
    toward = [float(v) for v in entry.get("toward", (1, 0, 0, 0))]
    if len(toward) != 4:
        raise ValueError(f"toward 需要 4 分量 (w,x,y,z): {toward}")
    q = glm.quat(*toward)
    size = [float(v) for v in entry.get("size", (1, 1))]
    if len(size) < 2:
        raise ValueError(f"size 至少 2 分量: {size}")
    sx, sy = size[0], size[1]
    verts_r = [glm.vec3(pos) + q * glm.vec3(x * sx, y * sy, 0.0)
               for x, y in cp_def.shape]
    n_r = q * glm.vec3(0.0, 0.0, 1.0)
    cx = (min(x for x, _ in cp_def.shape)
          + max(x for x, _ in cp_def.shape)) * sx / 2.0
    cy = (min(y for _, y in cp_def.shape)
          + max(y for _, y in cp_def.shape)) * sy / 2.0
    center_r = glm.vec3(pos) + q * glm.vec3(cx, cy, 0.0)
    return CheckpointGeom(
        cp_id=cp_def.id, name=cp_def.name,
        origin_b=pos_render_to_bullet(pos),
        normal_b=(n_r.x, -n_r.z, n_r.y),
        verts_b=[pos_render_to_bullet(v) for v in verts_r],
        center_r=(center_r.x, center_r.y, center_r.z))
