"""工程文件存取（3.2 赛道编辑器）：project/{id}/config.json 读写与数据模型。

纯逻辑模块：仅标准库，不 import 渲染/UI/glm。坐标一律渲染系原值存取
（Y-up、四元数 (w,x,y,z)），换算只在消费端——与 track_loader 分工。
工程 config 是 track config 的超集：多 generators[]（生成器组）、
references[]（参考图）、条目 gid（生成器组归属，序列化字段）。
uid 为运行时选择标识，永不序列化。"""
import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass
class GenGroup:
    """生成器组：gid=组标识（工程内唯一），id=barrier/generators 下生成器。
    组变换元数据（编辑重生成时保留整组缩放/旋转/位置）：
    toward=组朝向 (w,x,y,z)（共用局部坐标系基准，整组旋转时同步更新）；
    pos=组锚点（生成器脚本局部系原点 (0,0,0) 的世界位置——非质心，调参
    增删构件时锚点不动）；scale=组累计缩放因子。旧档缺字段均回退默认
    （旧档 pos=质心语义，编辑会话开启时自动迁移）。"""
    gid: str
    id: str
    params: dict = field(default_factory=dict)
    toward: tuple = (1.0, 0.0, 0.0, 0.0)
    pos: tuple = (0.0, 0.0, 0.0)
    scale: float = 1.0


@dataclass
class ModelObj:
    type: str
    pos: tuple = (0.0, 0.0, 0.0)              # 渲染系
    toward: tuple = (1.0, 0.0, 0.0, 0.0)      # (w,x,y,z)
    size: tuple = (1.0, 1.0, 1.0)             # 逐轴倍数
    texture: dict = field(default_factory=dict)  # {选项名: [r,g,b]|文件名}
    gid: str = None
    uid: int = None
    handles: list = field(default_factory=list)  # 创建手柄（见 parse_handle_entry）


@dataclass
class CheckpointObj:
    type: str
    pos: tuple = (0.0, 0.0, 0.0)
    toward: tuple = (1.0, 0.0, 0.0, 0.0)
    size: tuple = (1.0, 1.0)                  # shape 的 x/y 倍数（2 分量）
    gid: str = None
    uid: int = None
    handles: list = field(default_factory=list)  # 创建手柄（同上）


@dataclass
class ReferenceObj:
    file: str                # 工程目录内文件名
    pos: tuple = (0.0, 0.0, 0.0)              # 平面中心（贴地）
    yaw: float = 0.0
    size: tuple = (10.0, 10.0)                # 世界尺寸（米）
    opacity: float = 0.5
    top: bool = True                          # True=最上层（关深度测试）
    uid: int = None


@dataclass
class Project:
    pid: str
    name: str
    scene: str
    takeoff: tuple = (0.0, 2.0, 0.0, 0.0)     # (x,y,z,yaw°)
    start_is_end: bool = False
    generators: list = field(default_factory=list)
    models: list = field(default_factory=list)
    checkpoints: list = field(default_factory=list)
    references: list = field(default_factory=list)


def _vec(v, n, what) -> tuple:
    out = tuple(float(x) for x in v)
    if len(out) != n:
        raise ValueError(f"{what} 需要 {n} 分量: {v}")
    return out


def parse_model_entry(e: dict) -> ModelObj:
    """dict → ModelObj（生成器输出与 config 共用入口）；非法抛 ValueError"""
    if "type" not in e:
        raise ValueError("模型条目缺 type")
    tex = {}
    for k, v in dict(e.get("texture", {})).items():
        tex[str(k)] = ([float(c) for c in v] if isinstance(v, (list, tuple))
                       else str(v))
    return ModelObj(type=str(e["type"]),
                    pos=_vec(e["pos"], 3, "pos") if "pos" in e else (0.0,) * 3,
                    toward=_vec(e.get("toward", (1, 0, 0, 0)), 4, "toward"),
                    size=_vec(e.get("size", (1, 1, 1)), 3, "size"),
                    texture=tex, gid=e.get("gid"),
                    handles=[parse_handle_entry(h)
                             for h in e.get("handles", [])])


def parse_handle_entry(e: dict) -> dict:
    """dict → 创建手柄（归一化 dict：gen/params/pos/toward/scale[/carrier]）；
    生成器输出与工程 config 共用入口；非法抛 ValueError。
    手柄=生成器产物携带的「再生成入口」：记录新生成器的 id、参数与其在
    【所属生成器组脚本局部系】下的位置/朝向/缩放——世界换算由编辑器经
    组元数据（GenGroup pos/toward/scale）烘焙，父组的旋转/缩放/平移
    自动传导到新生成器落点。carrier=挂载载体在生成器输出物件列表
    （models+checkpoint 合并序）中的序号，仅生成器输出侧有意义，
    挂载到物件时剥除、不序列化。"""
    if not isinstance(e, dict) or not str(e.get("gen", "")):
        raise ValueError(f"创建手柄缺 gen: {e!r}")
    if "pos" not in e:
        raise ValueError(f"创建手柄缺 pos: {e!r}")
    sc = float(e.get("scale", 1.0))
    if sc <= 0.0:
        raise ValueError(f"创建手柄 scale 须为正数: {sc}")
    h = {"gen": str(e["gen"]), "params": dict(e.get("params", {})),
         "pos": _vec(e["pos"], 3, "手柄 pos"),
         "toward": _vec(e.get("toward", (1, 0, 0, 0)), 4, "手柄 toward"),
         "scale": sc}
    if "display" in e:
        # 标记显示位置（同局部系；缺省回落 pos=生成锚点）
        h["display"] = _vec(e["display"], 3, "手柄 display")
    if "carrier" in e:
        h["carrier"] = int(e["carrier"])
    return h


def parse_checkpoint_entry(e: dict) -> CheckpointObj:
    if "type" not in e:
        raise ValueError("检查点条目缺 type")
    return CheckpointObj(type=str(e["type"]),
                         pos=_vec(e["pos"], 3, "pos") if "pos" in e else (0.0,) * 3,
                         toward=_vec(e.get("toward", (1, 0, 0, 0)), 4, "toward"),
                         size=_vec(e.get("size", (1, 1)), 2, "size"),
                         gid=e.get("gid"),
                         handles=[parse_handle_entry(h)
                                  for h in e.get("handles", [])])


def _parse_reference(e: dict) -> ReferenceObj:
    if "file" not in e:
        raise ValueError("参考图条目缺 file")
    return ReferenceObj(file=str(e["file"]),
                        pos=_vec(e["pos"], 3, "pos") if "pos" in e else (0.0,) * 3,
                        yaw=float(e.get("yaw", 0.0)),
                        size=_vec(e.get("size", (10, 10)), 2, "size"),
                        opacity=float(e.get("opacity", 0.5)),
                        top=bool(e.get("top", True)))


def _handle_entries(obj) -> list:
    """物件上的创建手柄 → 可序列化 dict 列表（tuple → list，剥 carrier）"""
    out = []
    for h in obj.handles:
        e = {**h, "pos": list(h["pos"]), "toward": list(h["toward"])}
        if "display" in h:
            e["display"] = list(h["display"])
        out.append(e)
    return out


def model_entry(m: ModelObj) -> dict:
    e = {"type": m.type, "pos": list(m.pos), "toward": list(m.toward),
         "size": list(m.size)}
    if m.texture:
        e["texture"] = m.texture
    if m.gid is not None:
        e["gid"] = m.gid
    if m.handles:
        e["handles"] = _handle_entries(m)
    return e


def checkpoint_entry(c: CheckpointObj) -> dict:
    e = {"type": c.type, "pos": list(c.pos), "toward": list(c.toward),
         "size": list(c.size)}
    if c.gid is not None:
        e["gid"] = c.gid
    if c.handles:
        e["handles"] = _handle_entries(c)
    return e


def _reference_entry(r: ReferenceObj) -> dict:
    return {"file": r.file, "pos": list(r.pos), "yaw": r.yaw,
            "size": list(r.size), "opacity": r.opacity, "top": r.top}


def load_project(pid: str, root="project") -> Project:
    path = Path(root) / pid / "config.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    proj = Project(pid=pid, name=str(data["name"]), scene=str(data["scene"]),
                   takeoff=_vec(data.get("takeoff", (0, 2, 0, 0)), 4, "takeoff"),
                   start_is_end=bool(data.get("start_is_end", False)),
                   generators=[GenGroup(gid=str(g["gid"]), id=str(g["id"]),
                                        params=dict(g.get("params", {})),
                                        toward=_vec(g.get("toward",
                                                          (1, 0, 0, 0)), 4,
                                                    "toward"),
                                        pos=_vec(g.get("pos", (0, 0, 0)), 3,
                                                 "pos"),
                                        scale=float(g.get("scale", 1.0)))
                               for g in data.get("generators", [])],
                   models=[parse_model_entry(e) for e in data.get("models", [])],
                   checkpoints=[parse_checkpoint_entry(e)
                                for e in data.get("checkpoint", [])],
                   references=[_parse_reference(e)
                               for e in data.get("references", [])])
    gids = {g.gid for g in proj.generators}
    for o in proj.models + proj.checkpoints:
        if o.gid is not None and o.gid not in gids:
            raise ValueError(f"条目引用不存在的生成器组: {o.gid}")
    return proj


def save_project(proj: Project, root="project") -> None:
    """原子写：先 .tmp 后 replace（崩溃不留半档）"""
    data = {"name": proj.name, "scene": proj.scene,
            "takeoff": list(proj.takeoff),
            "start_is_end": proj.start_is_end,
            "generators": [{"gid": g.gid, "id": g.id, "params": g.params,
                            "toward": list(g.toward), "pos": list(g.pos),
                            "scale": g.scale}
                           for g in proj.generators],
            "models": [model_entry(m) for m in proj.models],
            "checkpoint": [checkpoint_entry(c) for c in proj.checkpoints],
            "references": [_reference_entry(r) for r in proj.references]}
    d = Path(root) / proj.pid
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "config.json.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    tmp.replace(d / "config.json")


# ---- Task 2：工程列表 / 新建 / 复制 / 删除 / 资产导入 ----
import re
import shutil

_PID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")   # 工程标识白名单


def auto_pid(text, unique_root=None) -> str:
    """名称 → 自动生成合法标识（用户裁定：UI 不再要求手填标识）。
    含非 ASCII 字符时取整段文本 UTF-8 的 sha256 哈希前 16 位（前缀 h_
    标示来源）；否则保留字母数字与 _-，其余字符（非法/空白）替换为
    下划线；空文本回退 "untitled"。结果 ≤64 字符、恒过 _PID_RE。
    unique_root 给定时保证返回值在该根目录下不与现存目录冲突（冲突
    追加 -2/-3…后缀）；None 不做冲突检查（导出走同名覆盖语义）。"""
    text = text or ""
    if any(ord(c) > 127 for c in text):
        pid = "h_" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    else:
        pid = re.sub(r"[^A-Za-z0-9_\-]", "_", text) or "untitled"
    if len(pid) > 64:
        pid = pid[:64]
    if unique_root is not None:
        base, i = pid, 2
        while (Path(unique_root) / pid).exists():
            suf = f"-{i}"
            pid = base[:64 - len(suf)] + suf
            i += 1
    return pid


@dataclass
class ProjectInfo:
    pid: str
    name: str = ""
    valid: bool = True
    error: str = ""


def list_projects(root="project") -> list:
    """枚举工程；非法标 invalid 不剔除（scene/track 惯例）"""
    root = Path(root)
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        if not d.is_dir() or not (d / "config.json").is_file():
            continue
        try:
            p = load_project(d.name, root)
            info = ProjectInfo(pid=d.name, name=p.name)
        except Exception as e:
            info = ProjectInfo(pid=d.name, valid=False, error=str(e))
            log.warning("invalid project '%s': %s", d.name, e)
        info.name = info.name or d.name
        out.append(info)
    return out


def create_project(pid, name, scene, root="project") -> Project:
    if not _PID_RE.match(pid or ""):
        raise ValueError(f"非法工程标识: {pid!r}（仅字母数字_-，≤64 字符）")
    if (Path(root) / pid).exists():
        raise FileExistsError(f"工程已存在: {pid}")
    proj = Project(pid=pid, name=name, scene=scene)
    save_project(proj, root)
    return proj


def copy_project(pid, new_pid, root="project") -> None:
    if not _PID_RE.match(new_pid or ""):
        raise ValueError(f"非法工程标识: {new_pid!r}")
    src, dst = Path(root) / pid, Path(root) / new_pid
    if not src.is_dir():
        raise FileNotFoundError(f"工程不存在: {pid}")
    if dst.exists():
        raise FileExistsError(f"工程已存在: {new_pid}")
    shutil.copytree(src, dst)


def delete_project(pid, root="project") -> None:
    shutil.rmtree(Path(root) / pid)   # 不存在时抛 FileNotFoundError（调用方先确认）


def import_asset(src, pid, prefix, root="project") -> str:
    """拷贝图片进工程目录，内容哈希命名（同内容幂等，不重复占空间）。
    返回工程目录内文件名。"""
    import hashlib
    src = Path(src)
    data = src.read_bytes()
    name = f"{prefix}_{hashlib.sha256(data).hexdigest()[:12]}{src.suffix.lower()}"
    d = Path(root) / pid
    d.mkdir(parents=True, exist_ok=True)
    target = d / name
    if not target.exists():
        target.write_bytes(data)
    return name


# ---- Task 3：工程导出为赛道（剥离生成器字段，track_loader 自校验） ----
def export_track(proj, track_id, track_root="track", barrier_root="barrier",
                 scene_root="scene", project_root="project") -> Path:
    """工程 → track/{track_id}/：剥离 gid/generators/references，拷贴图，
    经 load_track_dir 自校验后原子改名。失败清理临时目录并抛。"""
    from track_loader import load_track_dir
    if not proj.checkpoints:
        raise ValueError("导出前至少需要 1 个检查点")
    if not (Path(scene_root) / proj.scene / "config.json").is_file():
        raise ValueError(f"场景不存在: {proj.scene}")
    src_dir = Path(project_root) / proj.pid
    data = {"name": proj.name, "scene": proj.scene,
            "takeoff": list(proj.takeoff),
            "start_is_end": proj.start_is_end,
            "models": [model_entry(m) for m in proj.models],
            "checkpoint": [checkpoint_entry(c) for c in proj.checkpoints]}
    for e in data["models"] + data["checkpoint"]:
        e.pop("gid", None)                       # 剥离生成器归属
        e.pop("handles", None)                   # 剥离创建手柄（编辑器专属）
    tex_files = sorted({v for m in proj.models for v in m.texture.values()
                        if isinstance(v, str)})
    tdir = Path(track_root)
    tdir.mkdir(parents=True, exist_ok=True)
    tmp = tdir / f".tmp_export_{track_id}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir()
    try:
        (tmp / "config.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        for f in tex_files:
            src_f = src_dir / f
            if not src_f.is_file():
                raise FileNotFoundError(f"工程内缺少贴图文件: {f}")
            shutil.copy2(src_f, tmp / f)
        info = load_track_dir(tmp, barrier_root, scene_root)
        if not info.valid:
            raise ValueError(f"导出校验失败: {info.error}")
        dest = tdir / track_id
        if dest.exists():
            shutil.rmtree(dest)                 # 同名赛道整体覆盖（导出即最新）
        tmp.rename(dest)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return dest

# ---- 外部导出 fspak：条目收集（spec 2026-12-04-fspak-export 第 4 节）----

def _dir_entries(base, prefix: str) -> list:
    """目录下全部文件 → [(绝对路径, prefix/相对正斜杠 arcname)]；缺失抛。"""
    base = Path(base)
    if not base.is_dir():
        raise FileNotFoundError(f"目录不存在: {base}")
    return [(str(p), f"{prefix}/{p.relative_to(base).as_posix()}")
            for p in sorted(base.rglob("*")) if p.is_file()]


def _single_file_entry(path, arcname: str) -> tuple:
    if not Path(path).is_file():
        raise FileNotFoundError(f"文件不存在: {path}")
    return (str(path), arcname)


def _barrier_entries(mids, cids, gen_ids, barrier_root) -> list:
    """被引用的物件/生成器 → 条目；引用缺失抛 FileNotFoundError（导出中止）。"""
    entries = []
    for mid in sorted(mids):
        entries += _dir_entries(Path(barrier_root) / "models" / mid,
                                f"barrier/models/{mid}")
    for cid in sorted(cids):
        entries.append(_single_file_entry(
            Path(barrier_root) / "checkpoint" / f"{cid}.json",
            f"barrier/checkpoint/{cid}.json"))
    for gid in sorted(gen_ids):
        entries += _dir_entries(Path(barrier_root) / "generators" / gid,
                                f"barrier/generators/{gid}")
    return entries


def collect_project_pak_entries(proj, include_barriers=True,
                                include_generators=False, include_scene=True,
                                project_root="project",
                                barrier_root="barrier",
                                scene_root="scene") -> list:
    """工程包条目：project/<pid>/ 全目录 +（可选）被引用物件/生成器/场景。
    返回 [(绝对源路径, 数据根相对 arcname)]。"""
    entries = _dir_entries(Path(project_root) / proj.pid, f"project/{proj.pid}")
    if include_barriers:
        entries += _barrier_entries(
            {m.type for m in proj.models},
            {c.type for c in proj.checkpoints},
            {g.id for g in proj.generators} if include_generators else set(),
            barrier_root)
    if include_scene:
        entries += _dir_entries(Path(scene_root) / proj.scene,
                                f"scene/{proj.scene}")
    return entries


def collect_track_pak_entries(proj, track_id, staging_dir,
                              include_barriers=True, include_scene=True,
                              barrier_root="barrier", scene_root="scene",
                              project_root="project") -> list:
    """赛道包条目：在 staging_dir（**调用方持有**）跑 export_track（复用
    剥离/贴图/自校验）→ track/<track_id>/ +（可选）物件/场景。
    staging 生命周期须覆盖到 write_pak 消费之后（真值回归 2026-12-04：
    自管 TemporaryDirectory 返回即删，源路径失效）。无生成器开关（赛道档
    剥离生成器，spec 第 5 节）。"""
    dest = export_track(proj, track_id, track_root=staging_dir,
                        barrier_root=barrier_root, scene_root=scene_root,
                        project_root=project_root)
    entries = _dir_entries(dest, f"track/{track_id}")
    if include_barriers:
        entries += _barrier_entries(
            {m.type for m in proj.models},
            {c.type for c in proj.checkpoints},
            set(), barrier_root)
    if include_scene:
        entries += _dir_entries(Path(scene_root) / proj.scene,
                                f"scene/{proj.scene}")
    return entries
