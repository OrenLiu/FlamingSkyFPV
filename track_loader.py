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
    # 非单位 toward 下渲染侧引擎 turn_quat 底层会归一化，解析层同构归一化
    # 保证门几何与渲染一致
    q = glm.normalize(q)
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


@dataclass
class TrackModel:
    """赛道内一个障碍物实例（渲染原值 + 解析出的文件路径/替换表）"""
    type_id: str
    obj_path: str        # OBJ 绝对/相对运行目录路径（open_obj 直接消费）
    pos_r: tuple         # 渲染系（Model.goto 直接消费）
    quat_r: tuple        # (w,x,y,z) 渲染系（Model.turn_quat 直接消费）
    size: tuple          # 逐轴倍数 (w,h,l)（Model.size 语义）
    holder: dict         # 来自 barrier def（apply_texture_replacement 消费）
    texture: dict        # {选项名: [r,g,b] 或 "文件名"}


@dataclass
class TrackInfo:
    dir: Path = None
    name: str = ""
    scene: str = ""
    takeoff_pos_b: tuple = (0.0, 0.0, 2.0)
    takeoff_quat_b: tuple = (1.0, 0.0, 0.0, 0.0)   # (w,x,y,z)
    start_is_end: bool = False
    models: list = field(default_factory=list)
    checkpoints: list = field(default_factory=list)
    valid: bool = True
    error: str = ""


def _track_model(entry: dict, bm_cache: dict, barrier_root) -> TrackModel:
    mid = str(entry["type"])
    if mid not in bm_cache:
        bm_cache[mid] = load_barrier_model(mid, barrier_root)
    bm = bm_cache[mid]
    pos = tuple(float(v) for v in entry["pos"])
    quat = tuple(float(v) for v in entry.get("toward", (1, 0, 0, 0)))
    if len(quat) != 4:
        raise ValueError(f"toward 需要 4 分量 (w,x,y,z): {quat}")
    size = [float(v) for v in entry.get("size", (1, 1, 1))]
    if not 1 <= len(size) <= 3:
        raise ValueError(f"size 分量数非法: {size}")
    size = tuple(size + [1.0] * (3 - len(size)))
    tex = {}
    for k, v in dict(entry.get("texture", {})).items():
        if isinstance(v, (list, tuple)):
            if len(v) != 3:
                raise ValueError(f"颜色材质需要 [r,g,b] 三分量: {k}={v}")
            tex[str(k)] = [float(c) for c in v]
        else:
            tex[str(k)] = str(v)
    return TrackModel(type_id=mid, obj_path=str(bm.dir / bm.model),
                      pos_r=pos, quat_r=quat, size=size,
                      holder=bm.holder, texture=tex)


def load_track_dir(d, barrier_root="barrier", scene_root="scene") -> TrackInfo:
    """解析单个赛道目录（list_tracks 与编辑器导出自校验共用）。
    非法直接抛异常；调用方决定标 invalid（list_tracks）或报错（导出）。"""
    cp_cache, bm_cache = {}, {}
    data = json.loads((Path(d) / "config.json").read_text(encoding="utf-8"))
    name = str(data["name"])
    sc = str(data["scene"])
    if not (Path(scene_root) / sc / "config.json").is_file():
        raise FileNotFoundError(f"场景不存在: {sc}")
    takeoff = [float(v) for v in data["takeoff"]]
    if len(takeoff) < 3:
        raise ValueError(f"takeoff 至少 3 分量: {takeoff}")
    yaw = takeoff[3] if len(takeoff) > 3 else 0.0
    q_yaw = glm.angleAxis(glm.radians(yaw), glm.vec3(0, 1, 0))
    qb = quat_render_to_bullet((q_yaw.w, q_yaw.x, q_yaw.y, q_yaw.z))
    models = [_track_model(m, bm_cache, barrier_root)
              for m in data.get("models", [])]
    cps = []
    for c in data.get("checkpoint", []):
        cid = str(c["type"])
        if cid not in cp_cache:
            cp_cache[cid] = load_checkpoint_def(cid, barrier_root)
        cps.append(build_checkpoint_geom(c, cp_cache[cid]))
    if not cps:
        raise ValueError("赛道至少需要 1 个检查点")
    return TrackInfo(dir=Path(d), name=name, scene=sc,
                     takeoff_pos_b=pos_render_to_bullet(takeoff),
                     takeoff_quat_b=(qb.w, qb.x, qb.y, qb.z),
                     start_is_end=bool(data.get("start_is_end", False)),
                     models=models, checkpoints=cps)


def list_tracks(track_root="track", scene=None, barrier_root="barrier",
                scene_root="scene") -> list:
    """枚举赛道；非法标 invalid 不剔除（scene_loader 惯例）。
    scene 非 None 时只返回该场景的赛道（过滤，不是标 invalid）。"""
    root = Path(track_root)
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        try:
            data = json.loads((d / "config.json").read_text(encoding="utf-8"))
            str(data["name"])   # 缺 name 键的报错先于 scene 过滤（同原实现）
            sc = str(data["scene"])
            if scene is not None and sc != scene:
                continue
            info = load_track_dir(d, barrier_root, scene_root)
        except Exception as e:
            info = TrackInfo(dir=d, valid=False, error=str(e))
            log.warning("invalid track '%s': %s", d.name, e)
        info.name = info.name or d.name
        out.append(info)
    log.info("track scan: %d found (%d valid) scene=%s",
             len(out), sum(1 for i in out if i.valid), scene)
    return out


def _image_size(path: str) -> tuple:
    """读图片尺寸（惰性 import imageio——soup3D 依赖必在）；失败 (0,0)"""
    try:
        import imageio.v2 as imageio
        img = imageio.imread(path)
        return img.shape[1], img.shape[0]
    except Exception:
        return 0, 0


def apply_texture_replacement(mtl_data, holder: dict, texture: dict,
                              track_dir) -> int:
    """替换 open_mtl(data_only=True) 产物 Data 中 holder 匹配的材质。

    holder: {选项名: 原贴图文件名}（barrier config）；texture: {选项名:
    [r,g,b] 或 "新贴图文件名"}。纯 dict 手术：颜色→R/G/B 浮点+尺寸置 1
    （引擎纯色路径惯例）；贴图→("channel", 赛道目录路径, ch) 并尽量读新贴图
    实际尺寸（MixChannel 的 (w,h) 元数据；读不出保留原值）。返回替换材质数。
    """
    n = 0
    for mat in mtl_data._data.values():
        bc = mat["params"]["base_color"]
        for opt, orig in holder.items():
            if opt not in texture:
                continue
            hit = any(isinstance(bc[c], tuple) and bc[c][0] == "channel"
                      and Path(bc[c][1]).name == Path(orig).name
                      for c in "RGB")
            if not hit:
                continue
            new = texture[opt]
            if isinstance(new, list):
                bc["R"], bc["G"], bc["B"] = (float(new[0]), float(new[1]),
                                             float(new[2]))
                bc["width"] = bc["height"] = 1
            else:
                p = str(Path(track_dir) / str(new))
                w, h = _image_size(p)
                if w:
                    bc["width"], bc["height"] = w, h
                bc["R"] = ("channel", p, 0)
                bc["G"] = ("channel", p, 1)
                bc["B"] = ("channel", p, 2)
            n += 1
            break      # 一个材质只有一张漫反射贴图，首个命中即止
    return n
