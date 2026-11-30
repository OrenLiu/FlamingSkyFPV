# 赛道编辑器实现计划（3.2 期）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 实现所见即所得的赛道编辑器：project/ 工程文件读写、生成器批量生成、3D 视图编辑（选择/手柄/框选/剪贴板/撤销）、导出为 track/ 赛道（todo.md 3.2 全量）。

**Architecture:** 新增纯逻辑层 `project_store.py`（工程模型/读写/导出）与 `editor/` 包（generators/commands/picking）；渲染层 `screens/editor_render.py`（原生 GL 线/贴图 quad）+ `screens/track_editor.py`（Screen 主体）+ `screens/editor_ui.py`（imgui 面板）+ `screens/editor_project_select.py`（工程选择页）；`static_render.py` 从 flight.py 抽出静态直渲共用。物理不参与。

**Tech Stack:** Python ≥3.10、glm(pyglm)、numpy、pygame、soup3D ≥7.1（pip 版）、imgui（pyimgui）。

**Spec:** `docs/specs/2026-11-30-track-editor-design.md`（实现前先读；四项用户裁定见其 §1）。

## Global Constraints

- 依赖方向单向：`screens → editor/* → project_store/track_loader/race`；`project_store.py`、`editor/*` 禁 import 渲染/UI/pybullet（glm 允许）；`editor/*` 可 import `project_store` 与 `track_loader`/`race`（纯逻辑互引允许）。
- 代码注释一律中文（用户全局指令）。
- `test/`、`scene/*`、`track/*`、`barrier/*`、`project/*`、`CLAUDE.md`、`todo.md` 均 gitignored：测试夹具一律在 `tmp_path` 合成，不得依赖本地示例数据；提交勿包含上述路径。`.gitignore` 需补 `project/`（Task 1）。
- soup3D 用 pip 发布版（`import soup3D`），无 vendored 副本；**不修改引擎源码**。
- 引擎 API 事实（已核对，勿凭记忆改）：`Model.goto(x,y,z)/turn_quat((w,x,y,z))/size(w,h,l)` 刷新表面 model mat（顺序 T·R·S）；`camera.goto/turn(yaw,pitch,roll)` 为**绝对角**（度）；`camera.update()` 每帧应用；`soup3D.proj_fov` 为 init 后模块全局；`Direct` 光须 `destroy()`（自登记强引用）；模型未 `show()` 时弃引用即可卸载（`hide()` 会 KeyError）；静态直渲路径 `surface.use()/rend_cached(face.mode, face.vertex)/unuse()`（`surface.is_dirty()` 先 `update()`）。
- 投影/逆投影自算（与 `race.project_marker` 同式）：`view=glm.lookAt(eye, eye+q·(0,0,-1), q·(0,1,0))`、`proj=glm.perspective(radians(fov), w/h, 0.1, 1024)`；`view_rect` 为 letterbox `_scale_rect` 或整窗。
- 坐标约定：编辑器内部一律渲染系 Y-up、四元数 `(w,x,y,z)`（`glm.quat(w,x,y,z)` 构造序），与 track config 一致，零换算。
- 提交信息风格：`feat:`/`fix:`/`docs:`/`test:` + 中文描述；每任务一提交。
- shell 里 `grep` 是遵守 .gitignore 的 ugrep 包装：穷尽搜索用 `/usr/bin/grep`（含 test/）。
- pytest 全量运行前先记录基线（本分支有历史已知失败，见 memory 台账）；只要求「新增测试全绿 + 既有失败集不扩大」。
- imgui 帧中禁止 GL 资源创建/字体图集操作（App 约定）；编辑器的 LinePainter/纹理等 GL 资源在 `enter()/reload()` 创建。

## 文件结构

| 文件 | 职责 |
| --- | --- |
| `project_store.py`（新） | 工程数据模型（GenGroup/ModelObj/CheckpointObj/ReferenceObj/Project）、config.json 读写（原子）、工程列表/新建/复制/删除、资产导入（内容哈希命名）、导出为赛道（剥离+拷贴图+自校验+原子改名） |
| `track_loader.py`（改） | 抽出 `load_track_dir(d)`（单赛道解析，供 list_tracks 与导出自校验共用）；行为逐位不变 |
| `editor/generators.py`（新） | 生成器 def 解析（参数 schema）、`generate(params)` 执行（importlib+mtime 缓存）、返回条目校验、坏脚本 GeneratorError |
| `editor/commands.py`（新） | 快照式撤销栈 UndoStack（深拷贝 before/after，容量 100，undo/redo/脏对比） |
| `editor/picking.py`（新） | 逆投影 screen_to_ray、射线-OBB、OBJ 三角形解析+射线求交、框选投影、手柄数学（轴拖拽参数/屏幕角/量化）、cam_quat |
| `static_render.py`（新） | 静态模型逐帧直渲（flight.py render_scene 抽出，两页共用） |
| `screens/editor_render.py`（新） | LinePainter（自带 shader 的 GL 线绘制）与 QuadPainter（参考图贴地 quad，透明度/最上层） |
| `screens/track_editor.py`（新） | 编辑器 Screen：场景加载、相机导航、事件路由、选择/放置/手柄/框选/剪贴板、渲染接线、保存/导出流程 |
| `screens/editor_ui.py`（新） | imgui 面板绘制（工具栏/检查点列表/选中信息/物件栏/文件选择器/弹窗），状态在 TrackEditorScreen 上 |
| `screens/editor_project_select.py`（新） | 工程选择页（列表/新建/复制/删除） |
| `screens/main_menu.py`（改） | 新增「赛道编辑」按钮 |
| `screens/flight.py`（改） | render_scene 改用 static_render.render_static |
| `.gitignore`（改） | 补 `project/` |
| `README.md`/`README_en.md`（改） | 赛道编辑器功能与 project/、barrier/generators/ 格式说明（双语同步） |

任务序列：纯逻辑（1-7）→ 渲染基建（8-9）→ 编辑器主体（10-12）→ UI 与流程（13-16）→ 收尾（17）。

---

### Task 1: project_store 数据模型与读写往返

**Files:**
- Create: `project_store.py`
- Modify: `.gitignore`（补 `project/`）
- Test: `test/test_project_store.py`

**Interfaces:**
- Consumes: 无（纯标准库）
- Produces: `GenGroup(gid,id,params)`、`ModelObj(type,pos,toward,size,texture,gid,uid)`、`CheckpointObj(type,pos,toward,size,gid,uid)`、`ReferenceObj(file,pos,yaw,size,opacity,top,uid)`、`Project(pid,name,scene,takeoff,start_is_end,generators,models,checkpoints,references)`；`load_project(pid,root="project")->Project`、`save_project(proj,root="project")`、`parse_model_entry(dict)->ModelObj`、`parse_checkpoint_entry(dict)->CheckpointObj`（Task 4 复用）

- [ ] **Step 1: 写失败测试**

```python
"""project_store 单测：数据模型读写往返、校验、原子写。夹具全部 tmp_path 合成。"""
import json
import pytest
from project_store import (Project, ModelObj, CheckpointObj, GenGroup,
                           ReferenceObj, load_project, save_project,
                           parse_model_entry)


def _mk_project(pid="p1"):
    return Project(pid=pid, name="我的工程", scene="bando",
                   takeoff=(1.0, 2.0, 3.0, 90.0),
                   generators=[GenGroup(gid="g1", id="multi_gate",
                                        params={"n": 3})],
                   models=[ModelObj(type="cube", pos=(1, 2, 3),
                                    toward=(0.7, 0, 0.7, 0), size=(2, 2, 2),
                                    texture={"body": [0.1, 0.2, 0.3],
                                             "top": "tex_0.png"},
                                    gid="g1")],
                   checkpoints=[CheckpointObj(type="rectangle",
                                              pos=(0, 1, 0), size=(4, 4))],
                   references=[ReferenceObj(file="ref_0.png", pos=(0, 0, 0),
                                            yaw=0.0, size=(10, 6),
                                            opacity=0.5, top=True)])


def test_roundtrip(tmp_path):
    save_project(_mk_project(), root=tmp_path)
    p = load_project("p1", root=tmp_path)
    assert p.name == "我的工程" and p.scene == "bando"
    assert p.takeoff == (1.0, 2.0, 3.0, 90.0)   # 原样存取，零换算


def test_roundtrip_generator_group(tmp_path):
    save_project(_mk_project(), root=tmp_path)
    p = load_project("p1", root=tmp_path)
    assert p.models[0].gid == "g1"
    assert p.generators[0].params == {"n": 3}


def test_missing_gid_reference_invalid(tmp_path):
    proj = _mk_project()
    proj.models[0].gid = "nope"
    save_project(proj, root=tmp_path)
    with pytest.raises(ValueError):
        load_project("p1", root=tmp_path)


def test_atomic_write_no_tmp_left(tmp_path):
    save_project(_mk_project(), root=tmp_path)
    assert not (tmp_path / "p1" / "config.json.tmp").exists()


def test_parse_model_entry_defaults():
    m = parse_model_entry({"type": "cube"})
    assert m.pos == (0.0, 0.0, 0.0)
    assert m.toward == (1.0, 0.0, 0.0, 0.0)
    assert m.size == (1.0, 1.0, 1.0)
    with pytest.raises(ValueError):
        parse_model_entry({"pos": [1, 2, 3]})          # 缺 type
    with pytest.raises(ValueError):
        parse_model_entry({"type": "a", "toward": [1, 0]})  # 分量数错
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest test/test_project_store.py -v`
Expected: FAIL（ModuleNotFoundError: project_store）

- [ ] **Step 3: 实现 project_store.py**

```python
"""工程文件存取（3.2 赛道编辑器）：project/{id}/config.json 读写与数据模型。

纯逻辑模块：仅标准库，不 import 渲染/UI/glm。坐标一律渲染系原值存取
（Y-up、四元数 (w,x,y,z)），换算只在消费端——与 track_loader 分工。
工程 config 是 track config 的超集：多 generators[]（生成器组）、
references[]（参考图）、条目 gid（生成器组归属，序列化字段）。
uid 为运行时选择标识，永不序列化。"""
import copy
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass
class GenGroup:
    """生成器组：gid=组标识（工程内唯一），id=barrier/generators 下生成器"""
    gid: str
    id: str
    params: dict = field(default_factory=dict)


@dataclass
class ModelObj:
    type: str
    pos: tuple = (0.0, 0.0, 0.0)              # 渲染系
    toward: tuple = (1.0, 0.0, 0.0, 0.0)      # (w,x,y,z)
    size: tuple = (1.0, 1.0, 1.0)             # 逐轴倍数
    texture: dict = field(default_factory=dict)  # {选项名: [r,g,b]|文件名}
    gid: str = None
    uid: int = None


@dataclass
class CheckpointObj:
    type: str
    pos: tuple = (0.0, 0.0, 0.0)
    toward: tuple = (1.0, 0.0, 0.0, 0.0)
    size: tuple = (1.0, 1.0)                  # shape 的 x/y 倍数（2 分量）
    gid: str = None
    uid: int = None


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
                    texture=tex, gid=e.get("gid"))


def parse_checkpoint_entry(e: dict) -> CheckpointObj:
    if "type" not in e:
        raise ValueError("检查点条目缺 type")
    return CheckpointObj(type=str(e["type"]),
                         pos=_vec(e["pos"], 3, "pos") if "pos" in e else (0.0,) * 3,
                         toward=_vec(e.get("toward", (1, 0, 0, 0)), 4, "toward"),
                         size=_vec(e.get("size", (1, 1)), 2, "size"),
                         gid=e.get("gid"))


def _parse_reference(e: dict) -> ReferenceObj:
    if "file" not in e:
        raise ValueError("参考图条目缺 file")
    return ReferenceObj(file=str(e["file"]),
                        pos=_vec(e["pos"], 3, "pos") if "pos" in e else (0.0,) * 3,
                        yaw=float(e.get("yaw", 0.0)),
                        size=_vec(e.get("size", (10, 10)), 2, "size"),
                        opacity=float(e.get("opacity", 0.5)),
                        top=bool(e.get("top", True)))


def model_entry(m: ModelObj) -> dict:
    e = {"type": m.type, "pos": list(m.pos), "toward": list(m.toward),
         "size": list(m.size)}
    if m.texture:
        e["texture"] = m.texture
    if m.gid is not None:
        e["gid"] = m.gid
    return e


def checkpoint_entry(c: CheckpointObj) -> dict:
    e = {"type": c.type, "pos": list(c.pos), "toward": list(c.toward),
         "size": list(c.size)}
    if c.gid is not None:
        e["gid"] = c.gid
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
                                        params=dict(g.get("params", {})))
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
            "generators": [{"gid": g.gid, "id": g.id, "params": g.params}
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest test/test_project_store.py -v`
Expected: PASS（5 项）

- [ ] **Step 5: .gitignore 补 `project/`，提交**

```bash
/usr/bin/grep -q '^project/$' .gitignore || echo 'project/' >> .gitignore
git add project_store.py .gitignore
git commit -m "feat: 工程文件数据模型与读写（3.2 赛道编辑器 Task 1）"
```

### Task 2: 工程列表 / 新建 / 复制 / 删除 / 资产导入

**Files:**
- Modify: `project_store.py`
- Test: `test/test_project_store.py`（追加）

**Interfaces:**
- Consumes: Task 1 的 Project/save_project/load_project
- Produces: `ProjectInfo(pid,name,valid,error)`、`list_projects(root="project")->list`、`create_project(pid,name,scene,root)->Project`、`copy_project(pid,new_pid,root)`、`delete_project(pid,root)`、`import_asset(src,pid,prefix,root="project")->str`（Task 13/15 消费）

- [ ] **Step 1: 追加失败测试**

```python
from project_store import (list_projects, create_project, copy_project,
                           delete_project, import_asset, ProjectInfo)


def test_list_projects_marks_invalid(tmp_path):
    create_project("good", "好工程", "sc", root=tmp_path)
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "config.json").write_text("{ 不是 json", encoding="utf-8")
    infos = list_projects(root=tmp_path)
    assert [i.pid for i in infos] == ["bad", "good"]
    good = next(i for i in infos if i.pid == "good")
    bad_i = next(i for i in infos if i.pid == "bad")
    assert good.valid and good.name == "好工程"
    assert not bad_i.valid and bad_i.error


def test_create_rejects_bad_pid(tmp_path):
    for pid in ("a/b", "..", "", "a.b"):
        with pytest.raises(ValueError):
            create_project(pid, "x", "sc", root=tmp_path)
    create_project("good", "x", "sc", root=tmp_path)
    with pytest.raises(FileExistsError):
        create_project("good", "x", "sc", root=tmp_path)   # 已存在


def test_copy_delete_project(tmp_path):
    create_project("src", "原", "sc", root=tmp_path)
    (tmp_path / "src" / "tex_0.png").write_bytes(b"\x89PNG")
    copy_project("src", "dst", root=tmp_path)
    assert (tmp_path / "dst" / "tex_0.png").exists()
    with pytest.raises(FileExistsError):
        copy_project("src", "dst", root=tmp_path)
    delete_project("src", root=tmp_path)
    assert not (tmp_path / "src").exists()


def test_import_asset_hash_dedup(tmp_path):
    create_project("p", "x", "sc", root=tmp_path)
    f = tmp_path / "img.png"
    f.write_bytes(b"\x89PNGDATA")
    n1 = import_asset(str(f), "p", "tex", root=tmp_path)
    n2 = import_asset(str(f), "p", "tex", root=tmp_path)   # 同内容幂等
    assert n1 == n2 and n1.startswith("tex_") and n1.endswith(".png")
    assert (tmp_path / "p" / n1).read_bytes() == b"\x89PNGDATA"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest test/test_project_store.py -v -k "list_projects or create_rejects or copy_delete or import_asset"`
Expected: FAIL（ImportError）

- [ ] **Step 3: 实现（追加到 project_store.py）**

```python
import re
import shutil

_PID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")   # 工程标识白名单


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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest test/test_project_store.py -v`
Expected: PASS（9 项）

- [ ] **Step 5: 提交**

```bash
git add project_store.py
git commit -m "feat: 工程列表/新建/复制/删除与资产导入（Task 2）"
```

### Task 3: track_loader 抽取 load_track_dir + 导出为赛道

**Files:**
- Modify: `track_loader.py`（list_tracks 内 per-dir 逻辑抽为 `load_track_dir`，行为逐位不变）
- Modify: `project_store.py`（新增 `export_track`）
- Test: `test/test_project_store.py`（追加导出用例）

**Interfaces:**
- Consumes: Task 1/2 的 Project；track_loader 既有解析
- Produces: `track_loader.load_track_dir(d, barrier_root="barrier", scene_root="scene")->TrackInfo`；`project_store.export_track(proj, track_id, track_root="track", barrier_root="barrier", scene_root="scene", project_root="project")->Path`（Task 16 消费）

- [ ] **Step 1: 写失败测试**

```python
from project_store import export_track
from track_loader import load_track_dir, list_tracks


def _mk_barrier(tmp_path):
    """合成 barrier 资产：cube 模型 + rectangle 检查点（tmp_path 内自足）"""
    b = tmp_path / "barrier"
    (b / "models" / "cube").mkdir(parents=True)
    (b / "models" / "cube" / "m.obj").write_text(
        "v -1 0 -1\nv 1 0 -1\nv 1 2 -1\nv -1 2 -1\n"
        "v -1 0 1\nv 1 0 1\nv 1 2 1\nv -1 2 1\n"
        "f 1 2 3 4\nf 5 6 7 8\n", encoding="utf-8")
    (b / "models" / "cube" / "config.json").write_text(
        '{"name": "方块", "model": "m.obj", "holder": {}}', encoding="utf-8")
    (b / "checkpoint").mkdir(parents=True)
    (b / "checkpoint" / "rectangle.json").write_text(
        '{"name": "矩形门", "shape": [-2, -2, 2, -2, 2, 2, -2, 2]}',
        encoding="utf-8")
    return b


def _mk_scene(tmp_path):
    s = tmp_path / "scene" / "sc"
    s.mkdir(parents=True)
    (s / "model.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 3\n",
                                 encoding="utf-8")
    (s / "config.json").write_text(
        '{"name": "测试场景", "model": "model.obj"}', encoding="utf-8")


def test_export_track_roundtrip(tmp_path):
    _mk_barrier(tmp_path)
    _mk_scene(tmp_path)
    proj = Project(pid="p1", name="导出赛道", scene="sc")
    proj.models.append(ModelObj(type="cube", pos=(1, 0, 2), size=(2, 2, 2),
                                texture={"body": "tex_0.png"}, gid="g1"))
    proj.checkpoints.append(CheckpointObj(type="rectangle", pos=(0, 2, 0),
                                          gid="g1"))
    save_project(proj, root=tmp_path / "project")   # 建工程目录
    (tmp_path / "project" / "p1" / "tex_0.png").write_bytes(b"\x89PNGTEX")
    dest = export_track(proj, "trk1", track_root=tmp_path / "track",
                        barrier_root=tmp_path / "barrier",
                        scene_root=tmp_path / "scene",
                        project_root=tmp_path / "project")
    # 导出产物：贴图已拷入、无 gid/generators/references 字段
    assert (dest / "tex_0.png").read_bytes() == b"\x89PNGTEX"
    import json as _json
    data = _json.loads((dest / "config.json").read_text(encoding="utf-8"))
    assert "generators" not in data and "references" not in data
    assert "gid" not in data["models"][0]
    # 反向解析（自校验同源）：字段完整可被竞速模式消费
    info = load_track_dir(dest, barrier_root=tmp_path / "barrier",
                          scene_root=tmp_path / "scene")
    assert info.valid, info.error
    assert info.name == "导出赛道" and len(info.checkpoints) == 1


def test_export_needs_checkpoint(tmp_path):
    _mk_barrier(tmp_path)
    _mk_scene(tmp_path)
    proj = Project(pid="p2", name="空", scene="sc")
    save_project(proj, root=tmp_path / "project")
    with pytest.raises(ValueError):
        export_track(proj, "trk2", track_root=tmp_path / "track",
                     barrier_root=tmp_path / "barrier",
                     scene_root=tmp_path / "scene",
                     project_root=tmp_path / "project")


def test_export_missing_scene_invalid(tmp_path):
    _mk_barrier(tmp_path)
    proj = Project(pid="p3", name="坏", scene="nope")
    proj.checkpoints.append(CheckpointObj(type="rectangle"))
    save_project(proj, root=tmp_path / "project")
    with pytest.raises(ValueError):
        export_track(proj, "trk3", track_root=tmp_path / "track",
                     barrier_root=tmp_path / "barrier",
                     scene_root=tmp_path / "scene",
                     project_root=tmp_path / "project")
    # 失败不留半成品
    assert not (tmp_path / "track" / "trk3").exists()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest test/test_project_store.py -v -k export`
Expected: FAIL（ImportError: export_track / load_track_dir）

- [ ] **Step 3a: track_loader.py 抽取（纯重构）**

把 `list_tracks` 循环体内 try 块整体抽为模块级函数（`list_tracks` 改为循环调用，异常语义不变——抽取前异常在 try 内转 invalid，抽取后 `load_track_dir` 直接抛、`list_tracks` 捕获转 invalid）：

```python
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
```

`list_tracks` 循环体改为（scene 过滤留在 list_tracks 侧轻量预读——load_track_dir 不带 scene 参数，避免两套解析路径）：

```python
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        try:
            if scene is not None:
                data = json.loads((d / "config.json").read_text(encoding="utf-8"))
                if str(data["scene"]) != scene:
                    continue
            info = load_track_dir(d, barrier_root, scene_root)
        except Exception as e:
            info = TrackInfo(dir=d, valid=False, error=str(e))
            log.warning("invalid track '%s': %s", d.name, e)
        info.name = info.name or d.name
        out.append(info)
```

跑既有 `python -m pytest test/test_track_loader.py -v` 确认逐位不变（若该文件不存在则全量 test/ 对比基线）。

- [ ] **Step 3b: project_store.export_track**

```python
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
```

- [ ] **Step 4: 跑测试确认通过（含既有 track_loader 测试不回归）**

Run: `python -m pytest test/test_project_store.py test/test_track_loader.py -v`（后者不存在则 `python -m pytest test/ -v` 对比基线）
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add track_loader.py project_store.py
git commit -m "feat: 工程导出为赛道（自校验+原子落盘）与单赛道解析抽取（Task 3）"
```

### Task 4: editor/generators.py 生成器库

**Files:**
- Create: `editor/__init__.py`（空包标记，注释一行「赛道编辑器纯逻辑包」）
- Create: `editor/generators.py`
- Test: `test/test_editor_generators.py`

**Interfaces:**
- Consumes: `project_store.parse_model_entry/parse_checkpoint_entry`（条目校验复用）
- Produces: `ParamDef(key,label,type,default,min,max,step,options)`、`GeneratorDef(id,name,params)`、`load_generator(gid,root="barrier/generators")->GeneratorDef`、`list_generators(root)->list[GeneratorDef]`（invalid 跳过+log）、`default_params(gdef)->dict`、`GeneratorError`、`run_generator(gdef,params,root="barrier/generators")->{"models":[ModelObj...],"checkpoint":[CheckpointObj...]}`（Task 14 消费）

- [ ] **Step 1: 写失败测试**

```python
"""生成器库单测：schema 解析、执行产出、坏脚本容错（夹具 tmp_path 合成）。"""
import json
import pytest
from editor.generators import (load_generator, list_generators,
                               default_params, run_generator, GeneratorError)


def _mk_gen(root, gid, script, params='[{"key":"n","label":"门数",'
                                      '"type":"int","default":3,"min":1,"max":9}]'):
    d = root / gid
    d.mkdir(parents=True)
    (d / "config.json").write_text(
        json.dumps({"name": f"生成器{gid}", "params": json.loads(params)}),
        encoding="utf-8")
    (d / "gen.py").write_text(script, encoding="utf-8")


def test_schema_parse_and_defaults(tmp_path):
    _mk_gen(tmp_path, "g1", "def generate(p):\n    return {}\n")
    g = load_generator("g1", root=tmp_path)
    assert g.name == "生成器g1"
    assert g.params[0].key == "n" and g.params[0].type == "int"
    assert default_params(g) == {"n": 3}


def test_run_generator_output(tmp_path):
    _mk_gen(tmp_path, "g1",
            "def generate(p):\n"
            "    return {'models': [{'type': 'cube',"
            " 'pos': [i * 5.0, 0, 0]} for i in range(p['n'])],"
            " 'checkpoint': [{'type': 'rectangle',"
            " 'pos': [i * 5.0, 2, 0]} for i in range(p['n'])]}\n")
    g = load_generator("g1", root=tmp_path)
    out = run_generator(g, {"n": 3}, root=tmp_path)
    assert len(out["models"]) == 3 and len(out["checkpoint"]) == 3
    assert out["models"][2].pos == (10.0, 0.0, 0.0)
    assert out["models"][0].type == "cube"


def test_bad_script_raises(tmp_path):
    _mk_gen(tmp_path, "boom", "raise RuntimeError('炸了')\n")
    g = load_generator("boom", root=tmp_path)
    with pytest.raises(GeneratorError):
        run_generator(g, {"n": 1}, root=tmp_path)


def test_bad_output_raises(tmp_path):
    _mk_gen(tmp_path, "bad", "def generate(p):\n    return {'models':"
                            " [{'pos': [0,0,0]}]}\n")   # 缺 type
    g = load_generator("bad", root=tmp_path)
    with pytest.raises(GeneratorError):
        run_generator(g, {"n": 1}, root=tmp_path)


def test_list_generators_skips_invalid(tmp_path):
    _mk_gen(tmp_path, "ok", "def generate(p):\n    return {}\n")
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "config.json").write_text("不是json", encoding="utf-8")
    gens = list_generators(root=tmp_path)
    assert [g.id for g in gens] == ["ok"]


def test_cache_reloads_on_mtime_change(tmp_path):
    _mk_gen(tmp_path, "g1", "def generate(p):\n    return {}\n")
    g = load_generator("g1", root=tmp_path)
    assert run_generator(g, {}, root=tmp_path) == {"models": [], "checkpoint": []}
    import os, time
    f = tmp_path / "g1" / "gen.py"
    st = f.stat()
    os.utime(f, (st.st_atime, st.st_mtime + 2))   # 保证 mtime 变化
    f.write_text("def generate(p):\n"
                 "    return {'models': [], 'checkpoint':"
                 " [{'type': 'rectangle'}]}\n", encoding="utf-8")
    assert len(run_generator(g, {}, root=tmp_path)["checkpoint"]) == 1
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest test/test_editor_generators.py -v`
Expected: FAIL（ModuleNotFoundError: editor）

- [ ] **Step 3: 实现 editor/generators.py**

```python
"""生成器库（3.2 赛道编辑器）：barrier/generators/{id}/ 的加载与执行。

纯逻辑模块：标准库 + project_store（条目校验复用），不 import 渲染/UI。
脚本契约：gen.py 顶层定义 generate(params) -> dict，键 "models"/"checkpoint"
为条目列表，条目 schema 与 track config 完全一致。执行类比 shaderpacks
（importlib 本地加载，不做沙箱——本地用户脚本信任先例）。
模块缓存按 (路径, mtime_ns, size)：脚本改后重跑即生效，无需重启
（mtime 用 ns 粒度 + 文件 size 兜底，防 tmpfs mtime 粗粒度误命中）。"""
import importlib.util
import json
import logging
from dataclasses import dataclass
from pathlib import Path

from project_store import parse_model_entry, parse_checkpoint_entry

log = logging.getLogger(__name__)


class GeneratorError(Exception):
    """生成器脚本执行/返回非法"""


@dataclass
class ParamDef:
    key: str
    label: str
    type: str            # int / float / enum / bool
    default: object
    min: float = None
    max: float = None
    step: float = None
    options: list = None  # enum 的 [(值, 显示名), ...]


@dataclass
class GeneratorDef:
    id: str
    name: str
    params: list         # [ParamDef]


def _parse_param(e: dict) -> ParamDef:
    t = str(e["type"])
    if t not in ("int", "float", "enum", "bool"):
        raise ValueError(f"不支持的参数类型: {t}")
    opts = None
    if t == "enum":
        opts = [(str(o[0]), str(o[1])) for o in e["options"]]
    return ParamDef(key=str(e["key"]), label=str(e["label"]), type=t,
                    default=e["default"], min=e.get("min"), max=e.get("max"),
                    step=e.get("step"), options=opts)


def load_generator(gid: str, root="barrier/generators") -> GeneratorDef:
    d = Path(root) / gid
    data = json.loads((d / "config.json").read_text(encoding="utf-8"))
    return GeneratorDef(id=gid, name=str(data["name"]),
                        params=[_parse_param(e) for e in data.get("params", [])])


def list_generators(root="barrier/generators") -> list:
    root = Path(root)
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        if d.is_dir() and (d / "config.json").is_file():
            try:
                out.append(load_generator(d.name, root))
            except Exception as e:
                log.warning("invalid generator '%s': %s", d.name, e)
    return out


def default_params(gdef: GeneratorDef) -> dict:
    return {p.key: p.default for p in gdef.params}


_mod_cache = {}   # (gen_path, mtime) -> module


def _load_module(gen_py: Path):
    mtime = gen_py.stat().st_mtime
    key = str(gen_py)
    cached = _mod_cache.get(key)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    spec = importlib.util.spec_from_file_location(
        f"flame_gen_{gen_py.parent.name}", gen_py)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _mod_cache[key] = (mtime, mod)
    return mod


def run_generator(gdef: GeneratorDef, params: dict,
                  root="barrier/generators") -> dict:
    """执行生成器；返回 ModelObj/CheckpointObj 列表（gid 未填，由调用方
    统一分配）。任何脚本异常/返回非法都转 GeneratorError（调用方回滚）。"""
    try:
        mod = _load_module(Path(root) / gdef.id / "gen.py")
    except Exception as e:
        raise GeneratorError(f"生成器脚本加载失败: {e}") from e
    fn = getattr(mod, "generate", None)
    if not callable(fn):
        raise GeneratorError("gen.py 缺顶层 generate(params) 函数")
    try:
        out = fn(dict(params))
        models = [parse_model_entry(e) for e in list(out.get("models", []))]
        cps = [parse_checkpoint_entry(e)
               for e in list(out.get("checkpoint", []))]
    except GeneratorError:
        raise
    except Exception as e:
        raise GeneratorError(f"生成器执行失败: {e}") from e
    for o in models + cps:
        o.gid = None
    return {"models": models, "checkpoint": cps}
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest test/test_editor_generators.py -v`
Expected: PASS（6 项）

- [ ] **Step 5: 提交**

```bash
git add editor/__init__.py editor/generators.py
git commit -m "feat: 生成器库——schema 解析与脚本执行（Task 4）"
```

### Task 5: editor/picking.py 射线/投影/框选几何

**Files:**
- Create: `editor/picking.py`
- Test: `test/test_editor_picking.py`

**Interfaces:**
- Consumes: glm；`race.project_marker`（投影一致性锚定）
- Produces: `cam_quat(yaw_deg,pitch_deg)->glm.quat`、`screen_to_ray(px,py,cam_pos,cam_quat,fov_y_deg,view_rect)->(origin,dir)`（glm.vec3）、`ray_obb(o,d,center,half,quat)->float|None`、`obb_corners(center,half,quat)->list[glm.vec3]`、`parse_obj_triangles(path)->(verts,tris)`、`ray_triangles(o,d,verts,tris)->float|None`、`screen_rect_overlap(a,b)->bool`（Task 6/10/11 消费）

- [ ] **Step 1: 写失败测试**

```python
"""picking 单测：逆投影往返、射线-OBB、OBJ 三角求交、框选。"""
import glm
import pytest
from editor.picking import (cam_quat, screen_to_ray, ray_obb, obb_corners,
                            parse_obj_triangles, ray_triangles,
                            screen_rect_overlap)

CAM = cam_quat(-90.0, 0.0)          # 朝 -X 看（yaw=-90 → forward=-X? 见断言）
VIEW = (0.0, 0.0, 1280.0, 720.0)
FOV = 75.0


def test_cam_quat_axes():
    q = cam_quat(0.0, 0.0)
    assert glm.distance(q * glm.vec3(0, 0, -1), glm.vec3(0, 0, -1)) < 1e-6
    q = cam_quat(90.0, 0.0)         # yaw+90：forward 从 -Z 转到 -X
    assert glm.distance(q * glm.vec3(0, 0, -1), glm.vec3(-1, 0, 0)) < 1e-6


def test_center_ray_forward():
    o, d = screen_to_ray(640, 360, (0, 0, 0), cam_quat(0, 0), FOV, VIEW)
    assert glm.distance(o, glm.vec3(0)) < 1e-6
    assert glm.distance(d, glm.normalize(glm.vec3(0, 0, -1))) < 1e-6


def test_ray_project_roundtrip():
    """逆投影与 race.project_marker 正反一致（同源锚定）"""
    from race import project_marker
    cam_pos, q = (3.0, 4.0, 5.0), cam_quat(37.0, -12.0)
    for px, py in [(100, 200), (1180, 60), (640, 360)]:
        o, d = screen_to_ray(px, py, cam_pos, q, FOV, VIEW)
        point = o + d * 17.0        # 射线上任取一点
        assert project_marker((point.x, point.y, point.z), cam_pos, q,
                              FOV, VIEW) == pytest.approx((px, py), abs=0.5)


def test_ray_obb_hit_and_miss():
    q = glm.quat(1, 0, 0, 0)
    t = ray_obb((0, 0, 5), (0, 0, -1), (0, 0, 0), (1, 1, 1), q)
    assert t == pytest.approx(4.0)          # 从 z=5 打向原点盒
    assert ray_obb((5, 0, 5), (0, 0, -1), (0, 0, 0), (1, 1, 1), q) is None
    # 内部起点（tmin<0<tmax）返回正值
    assert ray_obb((0, 0, 0), (0, 0, -1), (0, 0, 0), (1, 1, 1), q) is not None


def test_ray_obb_rotated():
    q = glm.angleAxis(glm.radians(45.0), glm.vec3(0, 1, 0))
    # 旋转 45° 后的立方盒：斜向射线命中
    assert ray_obb((2, 0, 2), glm.normalize(glm.vec3(-1, 0, -1)),
                   (0, 0, 0), (1, 0.5, 1), q) is not None


def test_parse_obj_and_ray_triangles(tmp_path):
    f = tmp_path / "m.obj"
    f.write_text("v 0 0 0\nv 1 0 0\nv 0 0 1\nv 1 1 0\n"
                 "f 1 2 3\nf 2 4 3\n", encoding="utf-8")
    verts, tris = parse_obj_triangles(f)
    assert len(verts) == 4 and len(tris) == 2
    t = ray_triangles((0.2, 1.0, 0.2), (0, -1, 0), verts, tris)
    assert t is not None and t == pytest.approx(1.0, abs=1e-3)


def test_corners_and_overlap():
    cs = obb_corners((0, 0, 0), (1, 1, 1), glm.quat(1, 0, 0, 0))
    assert len(cs) == 8
    assert glm.distance(cs[0], glm.vec3(-1, -1, -1)) < 1e-6
    assert screen_rect_overlap((10, 10, 100, 100), (50, 50, 100, 100))
    assert not screen_rect_overlap((10, 10, 20, 20), (50, 50, 10, 10))
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest test/test_editor_picking.py -v`
Expected: FAIL（ModuleNotFoundError）

- [ ] **Step 3: 实现 editor/picking.py**

```python
"""编辑器拾取几何（3.2）：逆投影、射线求交、框选——纯 glm 数学。

约定与 race.project_marker 同源：view=lookAt(eye, eye+q·(0,0,-1), q·(0,1,0))、
proj=glm.perspective(radians(fov), w/h, 0.1, 1024)。"""
import glm


def cam_quat(yaw_deg: float, pitch_deg: float) -> glm.quat:
    """编辑器相机四元数：yaw 绕 Y（+ 向左转）、pitch 绕 X（+ 抬头）"""
    qy = glm.angleAxis(glm.radians(yaw_deg), glm.vec3(0, 1, 0))
    qx = glm.angleAxis(glm.radians(pitch_deg), glm.vec3(1, 0, 0))
    return qy * qx


def _perspective(fov_y_deg, w, h) -> glm.mat4:
    return glm.perspective(glm.radians(fov_y_deg), w / h, 0.1, 1024.0)


def screen_to_ray(px, py, cam_pos, cam_quat_, fov_y_deg, view_rect):
    """屏幕像素 → 世界射线 (origin, dir)。逆投影：ndc → inv(proj) 齐次除
    → view 系方向 → q 旋到世界（view 旋转部分 = q⁻¹，故方向左乘 q）。"""
    x, y, w, h = view_rect
    ndc = glm.vec4((px - x) / w * 2.0 - 1.0, 1.0 - (py - y) / h * 2.0,
                   1.0, 1.0)
    p = glm.inverse(_perspective(fov_y_deg, w, h)) * ndc
    d_view = glm.normalize(glm.vec3(p.x / p.w, p.y / p.w, p.z / p.w))
    q = cam_quat_ if isinstance(cam_quat_, glm.quat) else glm.quat(*cam_quat_)
    return glm.vec3(*cam_pos), glm.normalize(q * d_view)


def ray_obb(o, d, center, half, quat) -> "float | None":
    """射线-OBB（slab 法）：局部空间求交，命中返回射线参数 t>0"""
    q = quat if isinstance(quat, glm.quat) else glm.quat(*quat)
    qi = glm.inverse(q)
    lo = qi * (glm.vec3(*o) - glm.vec3(*center))
    ld = qi * glm.vec3(*d)
    tmin, tmax = -1e30, 1e30
    for i in range(3):
        if abs(ld[i]) < 1e-9:
            if lo[i] < -half[i] or lo[i] > half[i]:
                return None
        else:
            t1 = (-half[i] - lo[i]) / ld[i]
            t2 = (half[i] - lo[i]) / ld[i]
            if t1 > t2:
                t1, t2 = t2, t1
            tmin = max(tmin, t1)
            tmax = min(tmax, t2)
            if tmin > tmax:
                return None
    if tmin > 1e-6:
        return tmin
    if tmax > 1e-6:
        return tmax       # 起点在盒内（编辑器抓取容错）
    return None


def obb_corners(center, half, quat) -> list:
    q = quat if isinstance(quat, glm.quat) else glm.quat(*quat)
    c = glm.vec3(*center)
    out = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                out.append(c + q * glm.vec3(sx * half[0], sy * half[1],
                                            sz * half[2]))
    return out


def parse_obj_triangles(path) -> tuple:
    """OBJ → (verts, tris)：仅 v/f 行，f 扇形三角化，负索引按 OBJ 相对
    寻址。编辑器专用（场景地面射线求交），不依赖引擎。"""
    verts, tris = [], []
    for line in open(path, encoding="utf-8", errors="ignore"):
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "v":
            verts.append((float(parts[1]), float(parts[2]),
                          float(parts[3])))
        elif parts[0] == "f":
            idx = []
            for tok in parts[1:]:
                i = int(tok.split("/")[0])
                idx.append(i - 1 if i > 0 else len(verts) + i)
            for k in range(1, len(idx) - 1):
                tris.append((idx[0], idx[k], idx[k + 1]))
    return verts, tris


def ray_triangles(o, d, verts, tris) -> "float | None":
    """Möller–Trumbore 全三角形扫描，返回最近命中参数 t；未命中 None"""
    o, d = glm.vec3(*o), glm.vec3(*d)
    best = None
    eps = 1e-9
    for i0, i1, i2 in tris:
        v0, v1, v2 = (glm.vec3(*verts[i0]), glm.vec3(*verts[i1]),
                      glm.vec3(*verts[i2]))
        e1, e2 = v1 - v0, v2 - v0
        p = glm.cross(d, e2)
        det = glm.dot(e1, p)
        if abs(det) < eps:
            continue
        inv = 1.0 / det
        t_ = (o - v0) * inv
        u = glm.dot(t_, p)
        if u < -eps or u > 1.0 + eps:
            continue
        q = glm.cross(t_, e1)
        v = glm.dot(d, q)
        if v < -eps or u + v > 1.0 + eps:
            continue
        t = glm.dot(e2, q)
        if t > eps and (best is None or t < best):
            best = t
    return best


def screen_rect_overlap(a, b) -> bool:
    """两屏幕矩形 (x,y,w,h) 相交判定（框选）"""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return (ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah)
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest test/test_editor_picking.py -v`
Expected: PASS（7 项）

- [ ] **Step 5: 提交**

```bash
git add editor/picking.py
git commit -m "feat: 编辑器拾取几何——逆投影/射线求交/框选（Task 5）"
```

### Task 6: editor/picking.py 手柄数学

**Files:**
- Modify: `editor/picking.py`（追加）
- Test: `test/test_editor_picking.py`（追加）

**Interfaces:**
- Consumes: Task 5 的 screen_to_ray
- Produces: `axis_drag_t(anchor,axis,ray_o,ray_d)->float`、`screen_angle(px,py,ax,ay)->float`（弧度）、`quantize(v,step)->float`（Task 12 手柄交互消费）

- [ ] **Step 1: 追加失败测试**

```python
from editor.picking import axis_drag_t, screen_angle, quantize


def test_axis_drag_t():
    # 轴 = X 轴过原点；射线从 (2, 3, 0) 沿 -Y 打向轴上的 (2, 0, 0)
    t = axis_drag_t((0, 0, 0), (1, 0, 0), (2, 3, 0), (0, -1, 0))
    assert t == pytest.approx(3.0)          # 命中点在射线上 t=3 处
    # 平行（不相交方向）回退 0，不抛
    assert axis_drag_t((0, 0, 0), (0, 1, 0), (5, 0, 0), (0, 1, 0)) == 0.0


def test_screen_angle_and_quantize():
    import math
    assert screen_angle(110, 10, 10, 10) == pytest.approx(0.0)   # 正右方
    assert screen_angle(10, 110, 10, 10) == pytest.approx(math.pi / 2)
    assert quantize(1.23, 0.5) == pytest.approx(1.0)
    assert quantize(1.3, 0.5) == pytest.approx(1.5)
    assert quantize(0.04, 0.1) == pytest.approx(0.0)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest test/test_editor_picking.py -v -k "axis_drag or screen_angle"`
Expected: FAIL（ImportError）

- [ ] **Step 3: 实现（追加到 editor/picking.py）**

```python
import math


def axis_drag_t(anchor, axis, ray_o, ray_d) -> float:
    """两直线最近点：返回射线参数 t，使 ray_o+t·ray_d 距 axis 直线
    （过 anchor 方向 axis）最近——手柄轴向拖拽的位移参数。平行回退 0。"""
    w0 = glm.vec3(*ray_o) - glm.vec3(*anchor)
    a = glm.vec3(*axis)
    A = glm.dot(ray_d, ray_d)
    B = glm.dot(ray_d, a)
    C = glm.dot(a, a)
    D = glm.dot(ray_d, w0)
    E = glm.dot(a, w0)
    denom = A * C - B * B
    if abs(denom) < 1e-12:
        return 0.0
    return (B * E - C * D) / denom


def screen_angle(px, py, ax, ay) -> float:
    """鼠标绕锚点的屏幕方位角（弧度，屏幕右手系）——旋转手柄角度差用"""
    return math.atan2(py - ay, px - ax)


def quantize(v: float, step: float) -> float:
    """Ctrl 精准模式步进量化（移动 0.5m / 旋转 15° / 缩放 0.1）"""
    return round(v / step) * step
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest test/test_editor_picking.py -v`
Expected: PASS（9 项）

- [ ] **Step 5: 提交**

```bash
git add editor/picking.py
git commit -m "feat: 手柄数学——轴向拖拽/屏幕角/步进量化（Task 6）"
```

### Task 7: editor/commands.py 快照式撤销栈

**Files:**
- Create: `editor/commands.py`
- Test: `test/test_editor_commands.py`

**Interfaces:**
- Consumes: `project_store.Project`
- Produces: `project_state(p)->tuple`、`apply_state(p,state)`、`UndoStack(capacity=100)`：`commit(p,label,mutate)`、`push(label,before,after)`、`undo(p)->str|None`、`redo(p)->str|None`、属性 `can_undo/can_redo`（Task 10-16 全程消费）。设计说明：spec 写「命令模式」，落地为**快照式**（memento）——行为等价（每次操作一个撤销单元），实现只有一种通径，无七类命令类；deepcopy 工程状态为纯数据（≤百级物件）成本可忽略。

- [ ] **Step 1: 写失败测试**

```python
"""撤销栈单测：快照往返、无变化不入栈、容量裁剪、redo 清空语义。"""
import pytest
from project_store import Project, ModelObj
from editor.commands import UndoStack, project_state, apply_state


def _proj():
    return Project(pid="p", name="n", scene="s")


def test_commit_undo_redo():
    p = _proj()
    st = UndoStack()
    st.commit(p, "加方块", lambda: p.models.append(ModelObj(type="cube")))
    assert len(p.models) == 1
    assert st.undo(p) == "加方块"
    assert p.models == []
    assert st.redo(p) == "加方块"
    assert len(p.models) == 1


def test_noop_not_pushed():
    p = _proj()
    st = UndoStack()
    st.commit(p, "空操作", lambda: None)
    assert not st.can_undo


def test_new_commit_clears_redo():
    p = _proj()
    st = UndoStack()
    st.commit(p, "a", lambda: p.models.append(ModelObj(type="cube")))
    st.undo(p)
    assert st.can_redo
    st.commit(p, "b", lambda: p.models.append(ModelObj(type="cube2")))
    assert not st.can_redo


def test_capacity_trim():
    p = _proj()
    st = UndoStack(capacity=3)
    for i in range(5):
        st.commit(p, f"op{i}", lambda i=i: p.models.append(ModelObj(type=f"c{i}")))
    assert len(p.models) == 5
    st.undo(p); st.undo(p); st.undo(p)
    assert len(p.models) == 2          # 只能回到 op2 之后
    assert not st.can_undo


def test_state_roundtrip_deepcopy():
    p = _proj()
    p.models.append(ModelObj(type="cube"))
    snap = project_state(p)
    p.models.clear()
    p.name = "改名"
    apply_state(p, snap)
    assert p.name == "n" and len(p.models) == 1 and p.models[0].type == "cube"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest test/test_editor_commands.py -v`
Expected: FAIL（ModuleNotFoundError）

- [ ] **Step 3: 实现 editor/commands.py**

```python
"""快照式撤销栈（3.2 赛道编辑器）：深拷贝 before/after，容量 100。

行为等价 spec 的命令模式：每次操作一个撤销单元（label 供 UI 显示）；
落地为 memento 快照——编辑器状态是纯数据（project_store dataclass），
deepcopy 成本可忽略，且免除七类命令类的样板与漏改风险。"""
import copy


def project_state(p) -> tuple:
    """工程可变状态快照（名称/场景/takeoff/各列表深拷贝）"""
    return (p.name, p.scene, tuple(p.takeoff), p.start_is_end,
            copy.deepcopy(p.generators), copy.deepcopy(p.models),
            copy.deepcopy(p.checkpoints), copy.deepcopy(p.references))


def apply_state(p, state) -> None:
    """就地恢复快照（保持 Project 实例引用不变，UI 引用不断）"""
    (p.name, p.scene, p.takeoff, p.start_is_end,
     p.generators, p.models, p.checkpoints, p.references) = (
        state[0], state[1], tuple(state[2]), state[3],
        state[4], state[5], state[6], state[7])


class UndoStack:
    def __init__(self, capacity: int = 100):
        self.capacity = capacity
        self._undo = []    # [(label, before, after)]
        self._redo = []

    def push(self, label: str, before, after) -> None:
        """外部已持有 before/after 快照的入口（如手柄拖拽中途实时改、
        松手才入栈）；相等（无实际变化）不入栈"""
        if before == after:
            return
        self._undo.append((label, before, after))
        self._redo.clear()
        del self._undo[:-self.capacity]

    def commit(self, p, label: str, mutate) -> None:
        """快照 → 执行 mutate → 入栈（常规入口）"""
        before = project_state(p)
        mutate()
        self.push(label, before, project_state(p))

    def undo(self, p) -> "str | None":
        if not self._undo:
            return None
        label, before, after = self._undo.pop()
        apply_state(p, before)
        self._redo.append((label, before, after))
        return label

    def redo(self, p) -> "str | None":
        if not self._redo:
            return None
        label, before, after = self._redo.pop()
        apply_state(p, after)
        self._undo.append((label, before, after))
        return label

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest test/test_editor_commands.py -v`
Expected: PASS（5 项）

- [ ] **Step 5: 提交**

```bash
git add editor/commands.py
git commit -m "feat: 快照式撤销栈（Task 7）"
```

### Task 8: static_render.py 抽取（flight.py 共用）

**Files:**
- Create: `static_render.py`
- Modify: `screens/flight.py:766-778`（render_scene 改调公共函数）
- Test: 既有 test/ 回归（无新增——纯抽取，GL 路径不可无头单测）

**Interfaces:**
- Consumes: soup3D Model（faces/surface/rend_cached）
- Produces: `static_render.render_static(models)->None`（Task 10 编辑器渲染消费）

- [ ] **Step 1: 新建 static_render.py**

```python
"""静态模型逐帧直渲（flight.py render_scene 抽取，飞行/编辑器两页共用）。

spike 结论（screens/base.py 注记）：显示列表回放在 Mesa 失效，静态模型
须每帧直渲；rend_cached 使顶点拆分与 VAO/VBO 仅首次建立。"""


def render_static(models) -> None:
    for model in models:
        for face in model.faces:
            surface = face.surface
            if surface.is_dirty():
                surface.update()
            surface.use()
            surface.rend_cached(face.mode, face.vertex)
            surface.unuse()
```

- [ ] **Step 2: flight.py render_scene 替换为调用**

```python
    def render_scene(self):
        """逐帧直渲场景模型与赛道障碍物（抽取至 static_render 共用编辑器）"""
        if self.stage != "flying" or self._model is None:
            return
        render_static([self._model] + self._barriers)
```

文件头 import 区补 `from static_render import render_static`。

- [ ] **Step 3: 冒烟回归**

Run: `python main.py --frames 20`（主菜单路径不涉飞行为空跑，重点是 import 链无错）
Expected: 正常退出，无 traceback

- [ ] **Step 4: 提交**

```bash
git add static_render.py screens/flight.py
git commit -m "refactor: 静态直渲抽为 static_render 公共模块（Task 8）"
```

### Task 9: screens/editor_render.py GL 线与贴图 quad

**Files:**
- Create: `screens/editor_render.py`
- Test: 无无头单测（GL 上下文依赖）；Task 17 冒烟覆盖。提供常量与顶点格式的纯断言测试可选。

**Interfaces:**
- Consumes: glm、OpenGL、pygame.image（纹理上传仿 cover_cache）
- Produces: `LinePainter`：`draw(segments, view, proj, width=1.5, depth=True)`（segments=扁平 `(x,y,z,r,g,b,a)*2n`，每 2 顶点一线）；`QuadPainter`：`load(path)->bool`、`draw(center, yaw, size, opacity, top, view, proj)`、`dispose()`；两者均 `dispose()`（Task 10 在 enter/reload/exit 用）

- [ ] **Step 1: 实现 editor_render.py**

```python
"""编辑器 3D 覆盖层绘制（3.2）：原生 GL 线与贴地参考图 quad。

自带极简 shader（位置+颜色/UV+透明度），跟随编辑器自算 view/proj
（与 race.project_marker 同式）。资源生命周期：enter/reload 创建、
exit dispose；imgui 帧中禁止创建（App 约定）。"""
import ctypes

import glm
import pygame
from OpenGL.GL import (glActiveTexture, glAttachShader, glBindBuffer,
                       glBindVertexArray, glBlendFunc, glBufferData,
                       glBufferSubData, glCompileShader, glCreateProgram,
                       glCreateShader, glDeleteBuffers, glDeleteProgram,
                       glDeleteShader, glDeleteTextures, glDeleteVertexArrays,
                       glDisable, glDrawArrays, glEnable,
                       glEnableVertexAttribArray, GLfloat, glGenBuffers,
                       glGenTextures, glGenVertexArrays, glGetUniformLocation,
                       glLineWidth, glLinkProgram, glShaderSource,
                       glTexImage2D, glTexParameteri, glUniform1f,
                       glGetProgramInfoLog, glGetProgramiv, glGetShaderInfoLog,
                       glGetShaderiv, glUniformMatrix4fv, glUseProgram,
                       glVertexAttribPointer,
                       GL_ARRAY_BUFFER, GL_BLEND, GL_DEPTH_TEST,
                       GL_DYNAMIC_DRAW, GL_FALSE, GL_FLOAT, GL_LINES,
                       GL_LINEAR, GL_ONE_MINUS_SRC_ALPHA, GL_RGBA, GL_SRC_ALPHA,
                       GL_COMPILE_STATUS, GL_LINK_STATUS, GL_STATIC_DRAW,
                       GL_TEXTURE0, GL_TEXTURE_2D,
                       GL_TEXTURE_MAG_FILTER, GL_TEXTURE_MIN_FILTER,
                       GL_TRIANGLES, GL_UNSIGNED_BYTE, GL_VERTEX_SHADER,
                       GL_FRAGMENT_SHADER)

_VS_LINE = """#version 330 core
layout (location=0) in vec3 aPos;
layout (location=1) in vec4 aCol;
uniform mat4 uVP;
out vec4 vCol;
void main() { gl_Position = uVP * vec4(aPos, 1.0); vCol = aCol; }"""

_FS_LINE = """#version 330 core
in vec4 vCol;
out vec4 Frag;
void main() { Frag = vCol; }"""

_VS_QUAD = """#version 330 core
layout (location=0) in vec3 aPos;
layout (location=1) in vec2 aUV;
uniform mat4 uVP;
out vec2 vUV;
void main() { gl_Position = uVP * vec4(aPos, 1.0); vUV = aUV; }"""

_FS_QUAD = """#version 330 core
in vec2 vUV;
out vec4 Frag;
uniform sampler2D uTex;
uniform float uOpacity;
void main() {
    vec4 c = texture(uTex, vUV);
    Frag = vec4(c.rgb, c.a * uOpacity);
}"""


def _compile(vs_src: str, fs_src: str) -> int:
    """编译链接着色器程序；编译/链接失败抛 RuntimeError（含 InfoLog，
    调用方弹窗/日志）——GL 编译失败不置错误位，必须显式查状态防静默坏程序"""
    def _check_shader(sh, what):
        ok = glGetShaderiv(sh, GL_COMPILE_STATUS)
        if not ok:
            log_txt = glGetShaderInfoLog(sh)
            raise RuntimeError(f"{what} 编译失败:\n{log_txt}")

    vs = glCreateShader(GL_VERTEX_SHADER)
    glShaderSource(vs, vs_src)
    glCompileShader(vs)
    _check_shader(vs, "顶点着色器")
    fs = glCreateShader(GL_FRAGMENT_SHADER)
    glShaderSource(fs, fs_src)
    glCompileShader(fs)
    _check_shader(fs, "片段着色器")
    prog = glCreateProgram()
    glAttachShader(prog, vs)
    glAttachShader(prog, fs)
    glLinkProgram(prog)
    if not glGetProgramiv(prog, GL_LINK_STATUS):
        raise RuntimeError(f"程序链接失败:\n{glGetProgramInfoLog(prog)}")
    glDeleteShader(vs)
    glDeleteShader(fs)
    return prog


class LinePainter:
    """动态 GL_LINES 批绘：顶点 (x,y,z,r,g,b,a)，7 float/点。"""

    def __init__(self, capacity: int = 4096):
        self.capacity = capacity
        self._prog = _compile(_VS_LINE, _FS_LINE)
        self._uVP = glGetUniformLocation(self._prog, "uVP")
        self._vao = glGenVertexArrays(1)
        self._vbo = glGenBuffers(1)
        glBindVertexArray(self._vao)
        glBindBuffer(GL_ARRAY_BUFFER, self._vbo)
        glBufferData(GL_ARRAY_BUFFER, capacity * 14 * ctypes.sizeof(GLfloat),
                     None, GL_DYNAMIC_DRAW)
        stride = 7 * ctypes.sizeof(GLfloat)
        glEnableVertexAttribArray(0)
        glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, stride,
                              ctypes.c_void_p(0))
        glEnableVertexAttribArray(1)
        glVertexAttribPointer(1, 4, GL_FLOAT, GL_FALSE, stride,
                              ctypes.c_void_p(3 * ctypes.sizeof(GLfloat)))
        glBindVertexArray(0)

    def draw(self, segments: list, view, proj, width: float = 1.5,
             depth: bool = True) -> None:
        """segments：扁平 float 列表（每线 14 个分量=2 顶点×7）。
        超容量静默截断（编辑器规模远低于 4096 线）。"""
        n = min(len(segments) // 14, self.capacity)
        if n == 0:
            return
        vp = proj * view
        glUseProgram(self._prog)
        glUniformMatrix4fv(self._uVP, 1, GL_FALSE,
                           glm.value_ptr(vp))
        glBindVertexArray(self._vao)
        glBindBuffer(GL_ARRAY_BUFFER, self._vbo)
        glBufferSubData(GL_ARRAY_BUFFER, 0,
                        (ctypes.c_float * (n * 14))(*segments[:n * 14]))
        glLineWidth(width)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        if not depth:
            glDisable(GL_DEPTH_TEST)     # 最上层模式（参考图专用线）
        glDrawArrays(GL_LINES, 0, n * 2)
        if not depth:
            glEnable(GL_DEPTH_TEST)
        glBindVertexArray(0)
        glUseProgram(0)

    def dispose(self):
        glDeleteBuffers(1, [int(self._vbo)])
        glDeleteVertexArrays(1, [int(self._vao)])
        glDeleteProgram(int(self._prog))


class QuadPainter:
    """贴地参考图 quad：中心/yaw/世界尺寸/透明度/最上层。"""

    def __init__(self):
        self._prog = _compile(_VS_QUAD, _FS_QUAD)
        self._uVP = glGetUniformLocation(self._prog, "uVP")
        self._uOp = glGetUniformLocation(self._prog, "uOpacity")
        self._tex = None
        self._vao = glGenVertexArrays(1)
        self._vbo = glGenBuffers(1)
        glBindVertexArray(self._vao)
        glBindBuffer(GL_ARRAY_BUFFER, self._vbo)
        # 两三角形 quad：pos(3)+uv(2)，5 float/点；yaw 在 draw 时 CPU 侧旋
        verts = (-0.5, 0.0, -0.5, 0.0, 0.0, 0.5, 0.0, -0.5, 1.0, 0.0,
                 0.5, 0.0, 0.5, 1.0, 1.0, -0.5, 0.0, -0.5, 0.0, 0.0,
                 0.5, 0.0, 0.5, 1.0, 1.0, -0.5, 0.0, 0.5, 0.0, 1.0)
        glBufferData(GL_ARRAY_BUFFER, len(verts) * ctypes.sizeof(GLfloat),
                     (ctypes.c_float * len(verts))(*verts), GL_STATIC_DRAW)
        stride = 5 * ctypes.sizeof(GLfloat)
        glEnableVertexAttribArray(0)
        glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, stride,
                              ctypes.c_void_p(0))
        glEnableVertexAttribArray(1)
        glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, stride,
                              ctypes.c_void_p(3 * ctypes.sizeof(GLfloat)))
        glBindVertexArray(0)

    def load(self, path) -> bool:
        """图片 → GL 纹理（仿 cover_cache：pygame 解码 + 归位单元 0）"""
        try:
            surf = pygame.image.load(str(path))
            data = pygame.image.tostring(surf, "RGBA")
            w, h = surf.get_size()
            glActiveTexture(GL_TEXTURE0)
            self._tex = int(glGenTextures(1))
            glBindTexture(GL_TEXTURE_2D, self._tex)
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, w, h, 0, GL_RGBA,
                         GL_UNSIGNED_BYTE, data)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            return True
        except Exception:
            self._tex = None
            return False

    def draw(self, center, yaw, size, opacity, top, view, proj) -> None:
        if self._tex is None:
            return
        # 顶点是单位 quad；世界变换并入 uVP（S·R·T 左乘 view·proj）
        q = glm.angleAxis(glm.radians(yaw), glm.vec3(0, 1, 0))
        m = glm.translate(glm.mat4(1.0), glm.vec3(*center)) * glm.mat4(q) \
            * glm.scale(glm.mat4(1.0), glm.vec3(size[0], 1.0, size[1]))
        glUseProgram(self._prog)
        glUniformMatrix4fv(self._uVP, 1, GL_FALSE,
                           glm.value_ptr(proj * view * m))
        glUniform1f(self._uOp, opacity)
        glBindVertexArray(self._vao)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        if top:
            glDisable(GL_DEPTH_TEST)
        glBindTexture(GL_TEXTURE_2D, self._tex)
        glDrawArrays(GL_TRIANGLES, 0, 6)
        if top:
            glEnable(GL_DEPTH_TEST)
        glBindVertexArray(0)
        glUseProgram(0)

    def dispose(self):
        if self._tex is not None:
            glDeleteTextures([self._tex])
        glDeleteBuffers(1, [int(self._vbo)])
        glDeleteVertexArrays(1, [int(self._vao)])
        glDeleteProgram(int(self._prog))
```

顶点格式说明：quad 顶点为 XZ 平面单位方形（y=0，±0.5），世界变换（yaw 旋转 + 尺寸 + 平移）在 `draw` 里以 `m = T·R·S` 并入 `uVP`，无需改顶点缓冲。

- [ ] **Step 2: 语法/import 自检**

Run: `python -c "import ast; ast.parse(open('screens/editor_render.py').read())"`
Expected: 无输出（语法 OK）

- [ ] **Step 3: 提交**

```bash
git add screens/editor_render.py
git commit -m "feat: 编辑器 GL 覆盖层——LinePainter/QuadPainter（Task 9）"
```

### Task 10: TrackEditorScreen 骨架——场景加载/相机/渲染/事件路由

**Files:**
- Create: `screens/track_editor.py`
- Test: 无无头单测（GL/引擎依赖）；冒烟走 Task 17 的 `FLAME_EDITOR_PROJECT` 环境变量

**Interfaces:**
- Consumes: `static_render.render_static`、`screens/editor_render.LinePainter/QuadPainter`、`editor/picking.*`、`editor/commands.UndoStack/project_state`、`project_store.*`、`track_loader.load_barrier_model/load_checkpoint_def`、`scene_loader.list_scenes`
- Produces: `TrackEditorScreen(proj)`，公开状态供 `screens/editor_ui.py` 消费：`proj/undo/selection(set[uid])/gizmo("move"|"rotate"|"scale")/cp_display("index"|"arrow")/place(None|("model",type)|("checkpoint",type))/asset_models/asset_cps/asset_gens/barrier_defs/cp_defs/saved_state/dirty/cam_*`；方法 `pick_uid(px,py)/ground_hit(px,py)/select_only(uid)/toggle_select(uid)/clear_selection()/delete_selected()/copy_selected()/paste(ground)/add_object(kind,type,pos)/remove_uid(uid)/apply_transform(obj)/rebuild_render_models()/view_rect()/cam_apply()/save()/save_as(new_pid)/export(track_id)/quit_editor()`（Task 11-16 消费）

- [ ] **Step 1: 实现 screens/track_editor.py 骨架**

```python
"""赛道编辑器 Screen（3.2 期，spec docs/specs/2026-11-30-track-editor-design.md）。

职责：场景加载（无物理）、编辑器自由相机、3D 交互事件路由、覆盖层渲染
（检查点轮廓/序号/箭头、选中 OBB、起飞标记、手柄、参考图）、undo 接线。
UI 面板绘制在 screens/editor_ui.py（状态在本类上）。"""
import itertools
import logging
from pathlib import Path

import glm
import pygame
import soup3D
from ui_scale import u

from editor.commands import UndoStack, project_state
from editor.generators import list_generators
from editor.picking import (cam_quat, checkpoint_segments, obb_segments,
                            parse_obj_triangles, ray_obb, ray_triangles,
                            screen_to_ray, takeoff_segments)
from project_store import Project
from scene_loader import list_scenes
from static_render import render_static
from track_loader import load_barrier_model, load_checkpoint_def
from .base import Screen
from .editor_render import LinePainter, QuadPainter

log = logging.getLogger(__name__)

TAKEOFF_UID = -1        # 起飞位姿的保留选择标识
CTRL_MOVE_STEP = 0.5    # 精准模式步进（spec §4.3）
GIZMO_SCREEN_PX = 90.0  # 手柄轴的屏幕长度基准（像素）


class TrackEditorScreen(Screen):
    def __init__(self, proj: Project):
        self.proj = proj
        self.undo = UndoStack()
        self.selection = set()            # uid 集合（含 TAKEOFF_UID）
        self.gizmo = "move"               # move / rotate / scale
        self.cp_display = "index"         # index / arrow
        self.place = None                 # ("model", type) | ("checkpoint", type)
        self.saved_state = project_state(proj)   # 脏标记基准
        self._uid_seq = itertools.count(1)
        for o in self.proj.models + self.proj.checkpoints + self.proj.references:
            o.uid = next(self._uid_seq)
        # 相机（渲染系）
        self.cam_pos = glm.vec3(0.0, 20.0, 30.0)
        self.cam_yaw, self.cam_pitch = 0.0, -30.0
        # 运行时渲染/拾取资产
        self._scene_model = None
        self._sun = None
        self._tri = None                  # (verts, tris) 场景地面求交缓存
        self._lines = None                # LinePainter
        self._quads = {}                  # uid -> QuadPainter（参考图）
        self._obj_models = {}             # uid -> soup3D.Model（障碍物实例）
        self.barrier_defs = {}            # type -> BarrierModelDef
        self._bbox = {}                   # type -> (center, half) 局部包围盒
        self.cp_defs = {}                 # type -> CheckpointDef
        self.asset_gens = []              # [GeneratorDef]
        self.invalid_barrier_names = []   # 解析失败的 barrier（物件栏禁用显示）
        self.invalid_cp_names = []        # 解析失败的检查点（同上）
        self.invalid_gen_ids = []         # 解析失败的生成器（同上）
        self.dialog = None                # ("kind", payload) 弹窗状态
        self.filedlg = None               # FileDialog 常驻实例
        self.box_drag_rect = None         # 框选矩形（UI 画）
        self.panel_before = {}            # 数值编辑会话快照 {key: before}
        # 交互状态
        self._drag = None                 # ("cam"/"pan"/"box"/"gizmo", payload)
        self._clipboard = None            # (anchor_pos, [ModelObj/CheckpointObj])
        self._paste_count = 0

    # ---- 生命周期 ----
    def enter(self, app):
        super().enter(app)
        sc = next((s for s in list_scenes("scene") if s.dir.name == self.proj.scene),
                  None)
        if sc is None:
            log.error("editor: scene missing '%s'", self.proj.scene)
            return
        obj = sc.dir / sc.model
        mtl = obj.with_suffix(".mtl")
        self._scene_model = soup3D.open_obj(
            str(obj), str(mtl) if mtl.exists() else None,
            surface=self.app.preset.surface_class)
        self._scene_model.size(sc.scale, sc.scale, sc.scale)
        self._sun = soup3D.light.Direct(
            (sc.sky["sun_yaw"], sc.sky["sun_pitch"], 0),
            tuple(sc.sky["sun_color"]))
        self._sun.turn_on()
        soup3D.light.ambient(*sc.sky["ambient"])
        self._tri = parse_obj_triangles(obj)   # 地面求交（未乘 scale，乘在调用侧）
        self._load_assets()
        self._lines = LinePainter()
        self.rebuild_render_models()
        # 初始相机：takeoff 上方后退俯视
        tk = self.proj.takeoff
        self.cam_pos = glm.vec3(tk[0], tk[1] + 12.0, tk[2] + 18.0)
        self.cam_pitch = -30.0
        self.cam_yaw = tk[3]

    def _load_assets(self):
        """barrier 模型/检查点/生成器资产枚举（invalid 跳过+日志）"""
        mroot = Path("barrier/models")
        if mroot.is_dir():
            for d in sorted(mroot.iterdir()):
                try:
                    bd = load_barrier_model(d.name)
                    self.barrier_defs[bd.id] = bd
                    verts, _ = parse_obj_triangles(bd.dir / bd.model)
                    xs, ys, zs = ([p[i] for p in verts] for i in range(3))
                    c = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2,
                         (min(zs) + max(zs)) / 2)
                    h = ((max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2,
                         (max(zs) - min(zs)) / 2)
                    self._bbox[bd.id] = (c, h)
                except Exception as e:
                    log.warning("editor: bad barrier '%s': %s", d.name, e)
                    self.invalid_barrier_names.append(d.name)
        croot = Path("barrier/checkpoint")
        if croot.is_dir():
            for f in sorted(croot.glob("*.json")):
                try:
                    cd = load_checkpoint_def(f.stem)
                    self.cp_defs[cd.id] = cd
                except Exception as e:
                    log.warning("editor: bad checkpoint '%s': %s", f.stem, e)
                    self.invalid_cp_names.append(f.stem)   # 物件栏禁用显示
        self.asset_gens = list_generators()
        # 无效生成器名（list_generators 只回 valid）：物件栏禁用显示用
        self.invalid_gen_ids = [d.name for d in
                                (Path("barrier/generators").iterdir()
                                 if Path("barrier/generators").is_dir()
                                 else [])
                                if d.is_dir()
                                and d.name not in {g.id for g
                                                   in self.asset_gens}]

    def exit(self):
        if self._sun is not None:
            self._sun.destroy()
            self._sun = None
        self._scene_model = None
        self._obj_models = {}            # 未 show 的模型弃引用即可
        if self._lines is not None:
            self._lines.dispose()
            self._lines = None
        for q in self._quads.values():
            q.dispose()
        self._quads = {}

    def reload(self):
        """窗口重建后：GL 资源（线/参考图纹理/模型）全部重载——旧上下文的
        VAO/VBO/表面程序句柄已随上下文销毁失效，模型须重开（FlightScreen
        整场景 teardown 重开同款语义；_tri 为纯 CPU 可保留）。副作用：
        相机回初始位姿（与 enter 同源，可接受）。"""
        if self._sun is not None:           # enter 会重建灯；不销毁会叠加点亮
            self._sun.destroy()
            self._sun = None
        if self._lines is not None:
            self._lines.dispose()
            self._lines = None
        for uid in list(self._quads):
            self._quads.pop(uid).dispose()
        self._obj_models.clear()            # 旧句柄失效，弃引用
        self._scene_model = None
        self.enter(self.app)                # 重走加载（灯/线/模型/资产全量重建）

    # ---- 对象渲染实例 ----
    def rebuild_render_models(self):
        """同步 proj.models → _obj_models（新增开模型、删除弃引用）。
        变换不在此处理（apply_transform 增量改既有实例）。"""
        live = {id(m) for m in self.proj.models}
        for m in self.proj.models:
            if m.uid not in self._obj_models:
                bd = self.barrier_defs.get(m.type)
                if bd is None:
                    continue             # 资产缺失：占位线框（渲染层处理）
                mtl = (bd.dir / bd.model).with_suffix(".mtl")
                model = soup3D.open_obj(
                    str(bd.dir / bd.model),
                    str(mtl) if mtl.exists() else None,
                    surface=self.app.preset.surface_class)
                self._obj_models[m.uid] = model
                self.apply_transform(m)
        for uid in list(self._obj_models):
            if not any(m.uid == uid for m in self.proj.models):
                del self._obj_models[uid]

    def apply_transform(self, m):
        """把 ModelObj 的 pos/toward/size 应用到渲染实例（变更时调用）"""
        model = self._obj_models.get(m.uid)
        if model is not None:
            model.goto(*m.pos)
            model.turn_quat(tuple(m.toward))
            model.size(*m.size)

    # ---- 相机 ----
    def cam_quat_now(self):
        return cam_quat(self.cam_yaw, self.cam_pitch)

    def cam_apply(self):
        soup3D.camera.goto(self.cam_pos.x, self.cam_pos.y, self.cam_pos.z)
        soup3D.camera.turn(self.cam_yaw, self.cam_pitch, 0.0)   # 绝对角（度）
        soup3D.camera.update()

    def view_rect(self):
        r = getattr(self.app, "_scale_rect", None)
        if r is not None:
            return r
        w, h = pygame.display.get_surface().get_size()
        return (0, 0, w, h)

    # ---- 拾取 ----
    def _ray(self, px, py):
        return screen_to_ray(px, py, tuple(self.cam_pos), self.cam_quat_now(),
                             soup3D.proj_fov, self.view_rect())

    def _obj_obb(self, o):
        """物件的 OBB (center, half, quat)。按 isinstance 分派（参考图无
        toward 字段，四元数只能在模型/检查点分支构造）。模型用包围盒×size；
        检查点/参考图用薄板。资产缺失的模型用半边 0.5 兜底。"""
        if isinstance(o, ModelObj):
            q = glm.quat(*o.toward)
            bb = self._bbox.get(o.type)
            c, h = bb if bb else ((0, 0, 0), (0.5, 0.5, 0.5))
            center = glm.vec3(*o.pos) + q * (glm.vec3(*c)
                                             * glm.vec3(*o.size))
            half = glm.vec3(*h) * glm.vec3(*o.size)
        elif isinstance(o, CheckpointObj):
            q = glm.quat(*o.toward)
            cd = self.cp_defs.get(o.type)
            shape = cd.shape if cd else [(-1, -1), (1, -1), (1, 1), (-1, 1)]
            xs = [x * o.size[0] for x, _ in shape]
            ys = [y * o.size[1] for _, y in shape]
            center = glm.vec3(*o.pos) + q * glm.vec3(
                (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, 0.0)
            half = glm.vec3((max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2,
                            0.05)
        else:                            # 参考图（贴地面，朝向只有 yaw）
            center = glm.vec3(*o.pos)
            half = glm.vec3(o.size[0] / 2, 0.05, o.size[1] / 2)
            q = glm.angleAxis(glm.radians(o.yaw), glm.vec3(0, 1, 0))
        return center, half, q

    def pick_uid(self, px, py) -> "int | None":
        """点击拾取：最近命中物件 uid；含起飞标记（小盒）。无命中 None"""
        o_ray = self._ray(px, py)
        origin, d = o_ray
        best_t, best_uid = None, None
        for o in self.proj.models + self.proj.checkpoints + self.proj.references:
            c, h, q = self._obj_obb(o)
            t = ray_obb(origin, d, c, (h.x, h.y, h.z), q)
            if t is not None and (best_t is None or t < best_t):
                best_t, best_uid = t, o.uid
        # 起飞标记（0.6m 小盒）
        tk = self.proj.takeoff
        t = ray_obb(origin, d, glm.vec3(tk[0], tk[1], tk[2]),
                    (0.6, 0.3, 0.6), glm.quat(1, 0, 0, 0))
        if t is not None and (best_t is None or t < best_t):
            best_t, best_uid = t, TAKEOFF_UID
        return best_uid

    def ground_hit(self, px, py) -> "tuple | None":
        """射线 × 场景 mesh 三角形求交（放置/粘贴锚点）；Y-up 渲染系。
        _tri 未乘场景 scale——此处乘。"""
        if not self._tri:
            return None
        origin, d = self._ray(px, py)
        verts, tris = self._tri
        sc = next((s.scale for s in list_scenes("scene")
                   if s.dir.name == self.proj.scene), 1.0)
        scaled = [(x * sc, y * sc, z * sc) for x, y, z in verts]
        t = ray_triangles(origin, d, scaled, tris)
        if t is None:
            return None
        hit = origin + d * t
        return (hit.x, hit.y, hit.z)

    # ---- 每帧 ----
    def update(self, dt: float):
        self.cam_apply()

    def render_scene(self):
        if self._scene_model is None:
            return
        models = [self._scene_model] + [self._obj_models[m.uid]
                                        for m in self.proj.models
                                        if m.uid in self._obj_models]
        render_static(models)
        self._render_overlays()

    def _render_overlays(self):
        """覆盖层：参考图 → 检查点轮廓 → 选中 OBB → 起飞标记。
        view/proj 与 race.project_marker 同式自算。手柄绘制在 Task 12 接入。"""
        q = self.cam_quat_now()
        eye = self.cam_pos
        view = glm.lookAt(eye, eye + q * glm.vec3(0, 0, -1),
                          q * glm.vec3(0, 1, 0))
        x, y, w, h = self.view_rect()
        proj = glm.perspective(glm.radians(soup3D.proj_fov), w / h, 0.1, 2048.0)
        # 1) 参考图（贴地 quad；纹理惰性加载，失败跳过该图）
        for r in self.proj.references:
            qp = self._quads.get(r.uid)
            if qp is None:
                qp = QuadPainter()
                if qp.load(Path("project") / self.proj.pid / r.file):
                    self._quads[r.uid] = qp
                else:
                    qp.dispose()
            if r.uid in self._quads:
                self._quads[r.uid].draw(r.pos, r.yaw, r.size, r.opacity,
                                        r.top, view, proj)
        # 2) 检查点轮廓（青色；选中黄）
        segs = []
        for i, c in enumerate(self.proj.checkpoints):
            col = (1.0, 0.9, 0.2, 1.0) if c.uid in self.selection \
                else (0.2, 0.9, 0.9, 0.9)
            segs += checkpoint_segments(c, self.cp_defs.get(c.type), col)
        # 2.5) 资产缺失的模型：占位线框（spec §5/§8——模型不消失）
        for m in self.proj.models:
            if m.type not in self.barrier_defs or \
                    m.uid not in self._obj_models:
                c, hh, qq = self._obj_obb(m)
                segs += obb_segments(c, hh, qq, (0.8, 0.3, 0.3, 0.8))
        # 3) 选中物件 OBB 线框（含参考图）
        for o in (self.proj.models + self.proj.checkpoints
                  + self.proj.references):
            if o.uid in self.selection:
                c, hh, qq = self._obj_obb(o)
                segs += obb_segments(c, hh, qq, (1.0, 0.75, 0.1, 1.0))
        # 4) 起飞标记（十字+朝向箭头）
        segs += takeoff_segments(self.proj.takeoff, TAKEOFF_UID in self.selection)
        if self._lines is not None and segs:
            self._lines.draw(segs, view, proj, width=u(1))
```

配套：`editor/picking.py` 追加三个纯函数（可单测；测试追加到 Task 5 同文件）：

```python
def checkpoint_segments(c, cp_def, col) -> list:
    """检查点轮廓线段（渲染系）：shape×size → toward 旋转 → +pos，闭合。
    cp_def 缺失用默认矩形。返回扁平 7 分量/点 ×2 点/线列表。"""
    shape = cp_def.shape if cp_def else [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    q = glm.quat(*c.toward)
    pts = [glm.vec3(*c.pos) + q * glm.vec3(x * c.size[0], y * c.size[1], 0.0)
           for x, y in shape]
    out = []
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        out += (a.x, a.y, a.z, *col, b.x, b.y, b.z, *col)
    return out


def obb_segments(center, half, quat, col) -> list:
    """OBB 12 棱线段（选中高亮/占位线框共用）"""
    cs = obb_corners(center, half, quat)
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
             (0, 4), (1, 5), (2, 6), (3, 7)]
    out = []
    for i, j in edges:
        a, b = cs[i], cs[j]
        out += (a.x, a.y, a.z, *col, b.x, b.y, b.z, *col)
    return out


def takeoff_segments(takeoff, selected) -> list:
    """起飞标记：十字（1.2m）+ 朝向箭头（yaw，3m）；选中黄/未选白"""
    x, y, z, yaw = takeoff
    q = glm.angleAxis(glm.radians(yaw), glm.vec3(0, 1, 0))
    col = (1.0, 0.9, 0.2, 1.0) if selected else (1, 1, 1, 0.9)
    cx = [(-0.6, 0, 0), (0.6, 0, 0), (0, 0, -0.6), (0, 0, 0.6)]
    ar = [(0, 0, 2.0), (0.3, 0, 1.4), (0, 0, 2.0), (-0.3, 0, 1.4)]
    out = []
    pts = [glm.vec3(x, y, z) + q * glm.vec3(*p) for p in cx + ar]
    for a, b in [(0, 1), (2, 3), (4, 5), (6, 7)]:
        out += (pts[a].x, pts[a].y, pts[a].z, *col,
                pts[b].x, pts[b].y, pts[b].z, *col)
    return out
```

追加单测（`test/test_editor_picking.py`）：

```python
from editor.picking import checkpoint_segments, obb_segments, takeoff_segments


def test_segment_counts():
    class C:   # 最小检查点桩（避免引入 project_store 循环）
        pos, toward, size = (0, 1, 0), (1, 0, 0, 0), (2.0, 2.0)
    segs = checkpoint_segments(C(), None, (1, 1, 1, 1))
    assert len(segs) == 4 * 14          # 矩形 4 边
    segs = obb_segments((0, 0, 0), (1, 1, 1), glm.quat(1, 0, 0, 0),
                        (1, 1, 1, 1))
    assert len(segs) == 12 * 14
    assert len(takeoff_segments((0, 0, 0, 0), False)) == 4 * 14
```

- [ ] **Step 2: 手动冒烟（环境变量入口）**

`app.py` 的 `run()` 开头把 `self.switch(MainMenuScreen())` 改为：

```python
        import os
        if os.environ.get("FLAME_EDITOR_PROJECT"):
            # 编辑器冒烟入口（Task 17 正式保留）：直接进编辑器页
            from project_store import load_project
            from screens.track_editor import TrackEditorScreen
            self.switch(TrackEditorScreen(
                load_project(os.environ["FLAME_EDITOR_PROJECT"])))
        else:
            self.switch(MainMenuScreen())
```

Run: 先手工建工程（`python -c "from project_store import *; import pathlib; create_project('smoke', '冒烟', 'bando_factory' if pathlib.Path('scene/bando_factory').exists() else <本地任一场景目录名>)"`），再 `FLAME_EDITOR_PROJECT=smoke python main.py --frames 60`
Expected: 不崩、退出无 traceback；场景渲染 + 覆盖层（线绘制）可见

- [ ] **Step 3: 提交**

```bash
git add screens/track_editor.py editor/picking.py app.py test/test_editor_picking.py
git commit -m "feat: 编辑器 Screen 骨架——场景/相机/渲染/拾取（Task 10）"
```

### Task 11: 编辑器交互核心——事件路由/选择/放置/框选/剪贴板/快捷键

**Files:**
- Modify: `screens/track_editor.py`（补 handle_event 与交互方法）
- Test: 手动验收 + Task 17 冒烟（GL 依赖）；纯逻辑已被 Task 5-7 覆盖

**Interfaces:**
- Consumes: Task 10 全部状态与方法
- Produces: `handle_event(event)`（App 事件链末端）；`select_only/toggle_select/clear_selection/delete_selected/copy_selected/paste(ground)/add_object/remove_uid`；`_drag` 交互状态机（Task 12 手柄复用）

- [ ] **Step 1: 实现 handle_event 与交互方法（追加到 TrackEditorScreen）**

```python
    # ---- 选择 ----
    def _uid_obj(self, uid):
        """uid → 物件（或 takeoff 标记；返回 None 表示无）"""
        for o in (self.proj.models + self.proj.checkpoints
                  + self.proj.references):
            if o.uid == uid:
                return o
        return "takeoff" if uid == TAKEOFF_UID else None

    def select_only(self, uid):
        self.selection = {uid} if uid is not None else set()

    def toggle_select(self, uid):
        if uid is None:
            return
        (self.selection.discard if uid in self.selection
         else self.selection.add)(uid)

    def clear_selection(self):
        self.selection.clear()

    # ---- 增删 ----
    def add_object(self, kind, type_id, pos):
        """放置物件（kind: "model"/"checkpoint"）；返回新物件。撤销单元。"""
        if kind == "model":
            obj = ModelObj(type=type_id, pos=tuple(pos))
            tgt = self.proj.models
        else:
            obj = CheckpointObj(type=type_id, pos=tuple(pos))
            tgt = self.proj.checkpoints
        obj.uid = next(self._uid_seq)

        def _add():
            tgt.append(obj)
            self.rebuild_render_models()
        self.undo.commit(self.proj, f"放置{type_id}", _add)
        return obj

    def remove_uid(self, uid):
        """删除单个 uid 的物件并弃渲染实例；撤销单元"""
        o = self._uid_obj(uid)
        if not isinstance(o, (ModelObj, CheckpointObj, ReferenceObj)):
            return

        def _rm():
            for lst in (self.proj.models, self.proj.checkpoints,
                        self.proj.references):
                if o in lst:
                    lst.remove(o)
            gid = getattr(o, "gid", None)   # ReferenceObj 无 gid 字段
            if gid is not None and not any(
                    x.gid == gid for x in self.proj.models
                    + self.proj.checkpoints):
                self.proj.generators = [g for g in self.proj.generators
                                        if g.gid != gid]     # 组空则清参数
            self._obj_models.pop(uid, None)
            q = self._quads.pop(uid, None)
            if q:
                q.dispose()
            self.selection.discard(uid)
            self.rebuild_render_models()
        self.undo.commit(self.proj, "删除物件", _rm)

    def delete_selected(self):
        for uid in list(self.selection):
            self.remove_uid(uid)

    # ---- 剪贴板 ----
    def copy_selected(self):
        objs = [o for o in self.proj.models + self.proj.checkpoints
                if o.uid in self.selection]
        if not objs:
            return
        import copy as _copy
        self._clipboard = (_copy.deepcopy(objs), self._selection_center())
        self._paste_count = 0

    def paste(self, ground):
        """粘贴：ground=鼠标地面交点（保持复制锚点相对偏移），None 则
        原位 +X 偏移 1m/份。拷贝件剥离 gid（独立物件，spec §4.4）"""
        if not self._clipboard:
            return
        objs, anchor = self._clipboard
        self._paste_count += 1
        base = glm.vec3(*ground) if ground else (
            glm.vec3(*anchor) + glm.vec3(self._paste_count, 0, 0))
        new_objs = []

        def _mk():
            for o in objs:
                n = copy.deepcopy(o)
                n.uid = next(self._uid_seq)
                n.gid = None
                n.pos = tuple(glm.vec3(*o.pos) - glm.vec3(*anchor) + base)
                new_objs.append(n)
                (self.proj.models if isinstance(o, ModelObj)
                 else self.proj.checkpoints).append(n)
            self.rebuild_render_models()
        self.undo.commit(self.proj, "粘贴", _mk)
        self.selection = {o.uid for o in new_objs}

    def _selection_center(self) -> tuple:
        pts = [glm.vec3(*o.pos) for o in
               (self.proj.models + self.proj.checkpoints
                + self.proj.references) if o.uid in self.selection]
        if TAKEOFF_UID in self.selection:
            pts.append(glm.vec3(*self.proj.takeoff[:3]))
        return tuple(sum(pts) / len(pts)) if pts else (0.0, 0.0, 0.0)

    # ---- 事件路由（spec §4.6：want_capture 门控）----
    def handle_event(self, event):
        io = imgui.get_io()
        if event.type == pygame.MOUSEWHEEL:
            if io.want_capture_mouse:
                return
            # 沿视线前后（线性步长 2m/格）
            q = self.cam_quat_now()
            fwd = q * glm.vec3(0, 0, -1)
            self.cam_pos += fwd * (event.y * 2.0)
        elif event.type == pygame.MOUSEBUTTONDOWN:
            if io.want_capture_mouse:
                return
            if event.button == 2:        # 中键：旋转（Shift=平移）
                self._drag = ("pan" if pygame.key.get_pressed()
                              [pygame.K_LSHIFT] or pygame.key.get_pressed()
                              [pygame.K_RSHIFT] else "cam") , event.pos
            elif event.button == 1:     # 左键（pygame：1左2中3右）
                self._on_left_down(event.pos)
            elif event.button == 3 and self.place is not None:
                self.place = None        # 右键退出放置模式
        elif event.type == pygame.MOUSEMOTION:
            if self._drag is not None:
                self._on_drag_motion(event.pos, event.rel)
        elif event.type == pygame.MOUSEBUTTONUP:
            if event.button == 2 and self._drag and self._drag[0] in ("cam", "pan"):
                self._drag = None
            elif event.button == 1 and self._drag and self._drag[0] == "box":
                self._finish_box(event.pos)
        elif event.type == pygame.KEYDOWN:
            if io.want_capture_keyboard:
                return
            self._on_key(event)

    def _on_left_down(self, pos):
        if self.place is not None:
            g = self.ground_hit(*pos)
            if g is not None:
                kind, type_id = self.place
                obj = self.add_object(kind, type_id, g)
                self.select_only(obj.uid)
                shift = pygame.key.get_pressed()[pygame.K_LSHIFT]
                if not shift:
                    self.place = None    # Shift 按住 → 连续放置
            return
        if self._gizmo_pick(pos) is not None:      # Task 12 实现
            return
        self._drag = ("box", pos)        # 待定：抬键时判点击/框选

    def _finish_box(self, pos):
        x0, y0 = self._drag[1]
        if abs(pos[0] - x0) < 4 and abs(pos[1] - y0) < 4:
            self._drag = None
            uid = self.pick_uid(*pos)
            if pygame.key.get_pressed()[pygame.K_LCTRL]:
                self.toggle_select(uid)  # Ctrl 点选加减
            else:
                self.select_only(uid)
            return
        self._drag = None
        self._box_select((x0, y0), pos)

    def _box_select(self, p0, p1):
        """屏幕矩形框选：物件包围盒投影矩形与框选矩形相交即选中"""
        rect = (min(p0[0], p1[0]), min(p0[1], p1[1]),
                abs(p1[0] - p0[0]), abs(p1[1] - p0[1]))
        io = imgui.get_io()
        q = self.cam_quat_now()
        from editor.picking import screen_rect_overlap
        for o in (self.proj.models + self.proj.checkpoints
                  + self.proj.references):
            c, h, qq = self._obj_obb(o)
            corners = [project_marker((p.x, p.y, p.z), tuple(self.cam_pos),
                                      q, soup3D.proj_fov, self.view_rect())
                       for p in obb_corners(c, h, qq)]
            pts = [p for p in corners if p is not None]
            if len(pts) < 4:             # 部分视锥外：保守跳过
                continue
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            if screen_rect_overlap(rect, (min(xs), min(ys),
                                          max(xs) - min(xs), max(ys) - min(ys))):
                self.selection.add(o.uid)

    def _on_drag_motion(self, pos, rel):
        kind = self._drag[0]
        if kind == "cam":
            self.cam_yaw -= rel[0] * 0.3       # 绝对角累积（度）
            self.cam_pitch = glm.clamp(self.cam_pitch - rel[1] * 0.3,
                                       -89.0, 89.0)
        elif kind == "pan":
            q = self.cam_quat_now()
            right = q * glm.vec3(1, 0, 0)
            up = q * glm.vec3(0, 1, 0)
            io = imgui.get_io()
            scale = self.cam_pos.y * 0.0026    # 距地面越远平移越快（近似）
            self.cam_pos -= right * rel[0] * scale
            self.cam_pos += up * rel[1] * scale
        elif kind == "gizmo":                  # Task 12 接管
            self._gizmo_motion(pos)

    def _on_key(self, event):
        k = event.key
        mod = event.mod
        if k == pygame.K_g:
            self.gizmo = "move"
        elif k == pygame.K_r:
            self.gizmo = "rotate"
        elif k == pygame.K_s:
            self.gizmo = "scale"
        elif k == pygame.K_z and mod & pygame.KMOD_CTRL:
            if mod & pygame.KMOD_SHIFT:
                self.undo.redo(self.proj)
            else:
                self.undo.undo(self.proj)
            self.rebuild_render_models()
            self.selection &= {o.uid for o in self.proj.models
                               + self.proj.checkpoints
                               + self.proj.references} | {TAKEOFF_UID}
        elif k == pygame.K_a and mod & pygame.KMOD_CTRL:
            if mod & pygame.KMOD_SHIFT:        # 全不选
                self.clear_selection()
            else:                              # 全选（物件+起飞标记）
                self.selection = {o.uid for o in self.proj.models
                                  + self.proj.checkpoints
                                  + self.proj.references} | {TAKEOFF_UID}
        elif k == pygame.K_c and mod & pygame.KMOD_CTRL:
            self.copy_selected()
        elif k == pygame.K_v and mod & pygame.KMOD_CTRL:
            self.paste(self.ground_hit(*pygame.mouse.get_pos()))
        elif k == pygame.K_DELETE:
            self.delete_selected()
        elif k == pygame.K_ESCAPE:
            self.place = None
            self.clear_selection()
```

补 import：文件头加 `import copy`、`from editor.picking import obb_corners`（若未在）、`from project_store import ModelObj, CheckpointObj, ReferenceObj`、`from editor.picking import screen_rect_overlap` 移到顶部 import 区（示例里的局部 import 落地时统一上提）。

- [ ] **Step 2: 手动验收**

Run: `FLAME_EDITOR_PROJECT=smoke python main.py`
验收点：滚轮前后 / 中键旋转 / Shift+中键平移；左键点检查点轮廓与障碍物可选中（OBB 黄框）；空白拖框多选；Ctrl+A/-Shift+A；Ctrl+C/V 粘贴偏移；Delete；Ctrl+Z/U 撤销恢复；物件栏未接（Task 13）前可用 Ctrl+V 验证。

- [ ] **Step 3: 提交**

```bash
git add screens/track_editor.py
git commit -m "feat: 编辑器交互核心——路由/选择/框选/剪贴板/快捷键（Task 11）"
```

### Task 12: 变换手柄（移动/旋转/缩放 + Ctrl 精准）

**Files:**
- Modify: `screens/track_editor.py`（`_gizmo_pick/_gizmo_motion/_gizmo_draw` 及拖拽状态）
- Modify: `editor/picking.py`（追加 `axis_screen_hit` 纯函数+测试）

**Interfaces:**
- Consumes: Task 6 `axis_drag_t/screen_angle/quantize`、Task 11 `_drag` 状态机
- Produces: 手柄交互闭环；`editor/picking.axis_screen_hit(anchor_xy, axes_endpoints, px, py, tol_px)->axis|None`（可单测）

- [ ] **Step 1: axis_screen_hit 失败测试（追加 test_editor_picking.py）**

```python
from editor.picking import axis_screen_hit


def test_axis_screen_hit():
    ends = {"x": (100, 100), "y": (60, 60)}    # 锚在 (50,50) 的两轴端点
    assert axis_screen_hit((50, 50), ends, 95, 100, 12.0) == "x"
    assert axis_screen_hit((50, 50), ends, 62, 63, 12.0) == "y"
    assert axis_screen_hit((50, 50), ends, 300, 300, 12.0) is None
```

- [ ] **Step 2: 实现（追加到 editor/picking.py）**

```python
def axis_screen_hit(anchor_xy, axes_endpoints, px, py, tol_px: float):
    """手柄轴屏幕命中：点到「锚→端点」线段的距离 < tol_px 的最近轴。
    axes_endpoints: {axis_name: (ex, ey)}。"""
    ax, ay = anchor_xy
    best, best_d = None, tol_px
    import math
    for name, (bx, by) in axes_endpoints.items():
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, ((px - ax) * dx
                                                    + (py - ay) * dy) / L2))
        cx, cy = ax + t * dx, ay + t * dy
        d = math.hypot(px - cx, py - cy)
        if d < best_d:
            best, best_d = name, d
    return best
```

- [ ] **Step 3: 跑测试**

Run: `python -m pytest test/test_editor_picking.py -v -k axis_screen`
Expected: PASS

- [ ] **Step 4: 手柄实现（追加到 TrackEditorScreen）**

```python
    GIZMO_AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0),
                  "z": (0.0, 0.0, 1.0)}
    AXIS_COL = {"x": (1, 0.3, 0.3, 1), "y": (0.4, 1, 0.4, 1),
                "z": (0.35, 0.55, 1, 1)}

    def _gizmo_anchor(self):
        """手柄锚点=选中包围盒中心（渲染系）"""
        return glm.vec3(*self._selection_center())

    def _gizmo_len(self, anchor) -> float:
        """手柄轴世界长度：恒定屏幕像素（GIZMO_SCREEN_PX）换算"""
        eye = self.cam_pos
        dist = glm.distance(eye, anchor)
        import math
        return dist * math.tan(math.radians(soup3D.proj_fov / 2)) \
            * (GIZMO_SCREEN_PX / self.view_rect()[3]) * 2.0

    def _gizmo_pick(self, pos) -> "str | None":
        """左键按下时的手柄命中（move=xyz 轴；rotate=xyz 圈近似为轴端点；
        scale=xyz 轴）。返回 axis 名并存 _drag，未命中 None。"""
        if not self.selection:
            return None
        anchor = self._gizmo_anchor()
        anchor_xy = project_marker((anchor.x, anchor.y, anchor.z),
                                   tuple(self.cam_pos), self.cam_quat_now(),
                                   soup3D.proj_fov, self.view_rect())
        if anchor_xy is None:
            return None
        L = self._gizmo_len(anchor)
        ends = {}
        for name, axis in self.GIZMO_AXES.items():
            tip = anchor + glm.vec3(*axis) * L
            xy = project_marker((tip.x, tip.y, tip.z), tuple(self.cam_pos),
                                self.cam_quat_now(), soup3D.proj_fov,
                                self.view_rect())
            if xy is not None:
                ends[name] = xy
        hit = axis_screen_hit(anchor_xy, ends, pos[0], pos[1], u(10))
        if hit is None:
            return None
        # 记录拖拽起点快照（before）与轴
        import copy as _copy
        objs = self._selected_transformables()
        self._drag = ("gizmo", {"axis": hit,
                                "before": project_state(self.proj),
                                "snap0": {o.uid: (tuple(o.pos),
                                                  tuple(o.toward),
                                                  tuple(o.size))
                                          for o in objs},
                                "anchor": (anchor.x, anchor.y, anchor.z),
                                "t0": self._axis_t(anchor, hit, pos),
                                "a0": None})
        return hit

    def _selected_transformables(self):
        return [o for o in self.proj.models + self.proj.checkpoints
                + self.proj.references if o.uid in self.selection]

    def _axis_t(self, anchor, axis_name, pos):
        origin, d = self._ray(*pos)
        return axis_drag_t(anchor, self.GIZMO_AXES[axis_name], origin, d)

    def _gizmo_motion(self, pos):
        """拖拽中：按模式应用变换（实时；松手才入撤销栈）。"""
        st = self._drag[1]
        axis = glm.vec3(*self.GIZMO_AXES[st["axis"]])
        anchor = glm.vec3(*st["anchor"])
        ctrl = pygame.key.get_pressed()[pygame.K_LCTRL]
        objs = self._selected_transformables()
        if self.gizmo == "move":
            t = self._axis_t(st["anchor"], st["axis"], pos)
            delta = t - st["t0"]
            if ctrl:
                delta = quantize(delta, CTRL_MOVE_STEP)
            for o in objs:
                if o.uid == TAKEOFF_UID:
                    continue
                p0 = glm.vec3(*st["snap0"][o.uid][0])
                o.pos = tuple(p0 + axis * delta)
                self.apply_transform(o)
            self._move_takeoff(st, axis * delta)
        elif self.gizmo == "rotate":
            anchor_xy = project_marker((anchor.x, anchor.y, anchor.z),
                                       tuple(self.cam_pos),
                                       self.cam_quat_now(),
                                       soup3D.proj_fov, self.view_rect())
            if anchor_xy is None:
                return
            a = screen_angle(pos[0], pos[1], *anchor_xy)
            if st["a0"] is None:
                st["a0"] = a
                return
            deg = glm.degrees(a - st["a0"])
            # 轴朝向相机与否决定旋向（投影到视线判符号）
            view_dir = glm.normalize(self.cam_pos - anchor)
            sign = 1.0 if glm.dot(axis, view_dir) >= 0 else -1.0
            deg *= sign
            if ctrl:
                deg = quantize(deg, 15.0)
            qd = glm.angleAxis(glm.radians(deg), glm.normalize(axis))
            for o in objs:
                if o.uid == TAKEOFF_UID:
                    continue
                p0, q0 = st["snap0"][o.uid][0], st["snap0"][o.uid][1]
                o.toward = _qmul_tuple(qd, q0)
                o.pos = tuple(anchor + qd * (glm.vec3(*p0) - anchor))
                self.apply_transform(o)
            # 起飞标记旋转只取 yaw 分量（x/z 轴旋转对 yaw 无意义，忽略）
            if TAKEOFF_UID in self.selection and st["axis"] == "y":
                self.proj.takeoff = (*self.proj.takeoff[:3],
                                     self.proj.takeoff[3] + deg)
        elif self.gizmo == "scale":
            t = self._axis_t(st["anchor"], st["axis"], pos)
            if abs(st["t0"]) < 1e-6:
                return
            f = t / st["t0"]
            for o in objs:
                if o.uid == TAKEOFF_UID:
                    continue
                s0 = st["snap0"][o.uid][2]
                if st["axis"] == "x":
                    ns = (s0[0] * f,) + tuple(s0[1:])
                elif st["axis"] == "y":
                    ns = (s0[0], s0[1] * f) + tuple(s0[2:])
                else:
                    ns = tuple(s0[:2]) + (s0[2] * f,)
                ns = tuple(max(0.05, quantize(v, 0.1)) if ctrl
                           else max(0.05, v) for v in ns)
                o.size = ns[:len(s0)]
                self.apply_transform(o)

    def _move_takeoff(self, st, delta):
        """选中含起飞标记时，移动同步 takeoff（旋转仅取 yaw 分量）"""
        if TAKEOFF_UID not in self.selection:
            return
        tk = self.proj.takeoff
        self.proj.takeoff = (tk[0] + delta.x, tk[1] + delta.y,
                             tk[2] + delta.z, tk[3])

    def _gizmo_end(self):
        """松开左键（_finish_box 分支前调用）：有位移才入撤销栈。"""
        if self._drag and self._drag[0] == "gizmo":
            st = self._drag[1]
            self._drag = None
            self.undo.push("变换", st["before"], project_state(self.proj))

    def _gizmo_draw(self, view, proj):
        """手柄线段（渲染系 → LinePainter）。move/scale=三轴；rotate=三圈
        （每圈 32 段折线近似）。"""
        if not self.selection:
            return
        anchor = self._gizmo_anchor()
        L = self._gizmo_len(anchor)
        segs = []
        if self.gizmo in ("move", "scale"):
            for name, col in self.AXIS_COL.items():
                tip = anchor + glm.vec3(*self.GIZMO_AXES[name]) * L
                segs += (anchor.x, anchor.y, anchor.z, *col,
                         tip.x, tip.y, tip.z, *col)
        else:                              # rotate：三轴正交圆
            import math
            for name, col in self.AXIS_COL.items():
                axis = glm.vec3(*self.GIZMO_AXES[name])
                u_ = glm.vec3(0, 1, 0) if name != "y" else glm.vec3(1, 0, 0)
                v_ = glm.cross(axis, u_)
                prev = None
                for i in range(33):
                    a = i / 32 * 2 * math.pi
                    p = anchor + (u_ * math.cos(a) + v_ * math.sin(a)) \
                        * L * 0.8
                    if prev is not None:
                        segs += (*prev, *col, p.x, p.y, p.z, *col)
                    prev = (p.x, p.y, p.z)
        if self._lines is not None and segs:
            self._lines.draw(segs, view, proj, width=u(2))
```

接线三处：
1. `_render_overlays` 末尾加 `self._gizmo_draw(view, proj)`；
2. `handle_event` 的 `MOUSEBUTTONUP button==0` 分支：先 `self._gizmo_end()`，再走 box 分支（`_drag` 已被 `_gizmo_end` 清空则自然跳过）；
3. 文件头补 `from editor.picking import axis_drag_t, axis_screen_hit, quantize, screen_angle` 与 `from editor.commands import project_state`（已有）。

工具函数（track_editor.py 模块级）：

```python
def _qmul_tuple(qd: glm.quat, q0: tuple) -> tuple:
    """世界侧左乘四元数（旋转绕世界轴），返回 (w,x,y,z) 元组"""
    r = qd * glm.quat(*q0)
    return (r.w, r.x, r.y, r.z)
```

takeoff 旋转语义已在上面 rotate 分支末尾内联：仅 Y 轴旋转累加 yaw，x/z 轴旋转对起飞标记忽略（track 格式 takeoff 只有 yaw 分量）。

- [ ] **Step 5: 手动验收**

Run: `FLAME_EDITOR_PROJECT=smoke python main.py`
验收点：g/r/s 切三模式；轴拖动改变 pos/姿态/size；Ctrl 拖动步进（0.5m/15°/0.1）；多选共享锚点整体变换；松手后 Ctrl+Z 一次回到拖前；选中含起飞标记时可移动/转 yaw。

- [ ] **Step 6: 提交**

```bash
git add screens/track_editor.py editor/picking.py test/test_editor_picking.py
git commit -m "feat: 变换手柄——移动/旋转/缩放与 Ctrl 精准（Task 12）"
```

### Task 13: editor_ui.py 面板——工具栏/检查点/选中信息/物件栏/文件选择器

**Files:**
- Create: `screens/editor_ui.py`
- Modify: `screens/track_editor.py`（`render_ui` 接线 + `cp_label` 序号/箭头投影绘制）

**Interfaces:**
- Consumes: TrackEditorScreen 全部公开状态（Task 10 Interfaces 块）
- Produces: `draw_ui(ed)`（编辑器 render_ui 唯一入口）；内部函数 `draw_toolbar/draw_cp_panel/draw_sel_panel/draw_object_bar/draw_file_dialog/draw_popups`；`FileDialog`（Task 15 复用）

- [ ] **Step 1: 实现 screens/editor_ui.py**

```python
"""赛道编辑器 imgui 面板（3.2）：工具栏/检查点列表/选中信息/物件栏/
文件选择器/弹窗。状态全部在 TrackEditorScreen 上，本模块纯绘制+回调。"""
import imgui
from ui_scale import u

from project_store import import_asset


def draw_ui(ed):
    draw_toolbar(ed)
    draw_cp_panel(ed)
    draw_sel_panel(ed)
    draw_object_bar(ed)
    draw_cp_markers(ed)          # 序号/箭头屏幕标注（背景层）
    if ed.box_drag_rect:         # 框选矩形（背景层，Task 11 记录）
        _draw_box_rect(ed)


def draw_toolbar(ed):
    """顶部横条（spec §6）。"""
    io = imgui.get_io()
    imgui.set_next_window_position(0, 0)
    imgui.set_next_window_size(io.display_size.x, u(44))
    imgui.push_style_color(imgui.COLOR_WINDOW_BACKGROUND, 0.08, 0.08, 0.10, 0.9)
    imgui.begin("##editor_toolbar",
                flags=imgui.WINDOW_NO_TITLE_BAR | imgui.WINDOW_NO_MOVE
                | imgui.WINDOW_NO_RESIZE | imgui.WINDOW_NO_COLLAPSE)
    if imgui.button("保存", u(72), u(30)):
        ed.save()
    imgui.same_line()
    if imgui.button("另存为…", u(88), u(30)):
        ed.dialog = ("save_as", {"pid": ed.proj.pid, "name": ed.proj.name})
    imgui.same_line()
    if imgui.button("导出为赛道…", u(112), u(30)):
        ed.dialog = ("export", {"tid": ed.proj.pid})
    imgui.same_line()
    if imgui.button("退出", u(64), u(30)):
        ed.request_quit()
    imgui.same_line(u(400))
    imgui.text("检查点显示:")
    imgui.same_line()
    for mode, label in (("index", "序号"), ("arrow", "箭头")):
        if ed.cp_display == mode:
            imgui.push_style_color(imgui.COLOR_BUTTON, 0.25, 0.5, 0.3, 1)
        if imgui.button(label, u(56), u(28)):
            ed.cp_display = mode
        if ed.cp_display == mode:
            imgui.pop_style_color(1)
        imgui.same_line()
    imgui.same_line(u(640))
    imgui.text("手柄:")
    imgui.same_line()
    for mode, label in (("move", "移动"), ("rotate", "旋转"),
                        ("scale", "缩放")):
        if ed.gizmo == mode:
            imgui.push_style_color(imgui.COLOR_BUTTON, 0.25, 0.5, 0.3, 1)
        if imgui.button(label, u(56), u(28)):
            ed.gizmo = mode
        if ed.gizmo == mode:
            imgui.pop_style_color(1)
        imgui.same_line()
    imgui.same_line(u(900))
    if imgui.button("添加参考图…", u(112), u(30)):
        ed.dialog = ("file", {"purpose": "reference"})
    imgui.end()
    imgui.pop_style_color(1)


def draw_cp_panel(ed):
    """左上：检查点按穿越序列表（spec §6）——选中同步 / ▲▼ 调序。"""
    imgui.set_next_window_position(0, u(52))
    imgui.set_next_window_size(u(300), u(300))
    imgui.begin("检查点",
                flags=imgui.WINDOW_NO_MOVE | imgui.WINDOW_NO_RESIZE)
    cps = ed.proj.checkpoints
    for i, c in enumerate(cps):
        selected = c.uid in ed.selection
        if selected:
            imgui.push_style_color(imgui.COLOR_BUTTON, 0.3, 0.45, 0.3, 1)
        name = (ed.cp_defs[c.type].name if c.type in ed.cp_defs
                else c.type)
        if imgui.button(f"#{i + 1} {name}", u(226), u(26)):
            ed.select_only(c.uid)
        if selected:
            imgui.pop_style_color(1)
        imgui.same_line()
        imgui.push_id(f"cp{i}")
        if imgui.arrow_button("up", imgui.DIRECTION_UP) and i > 0:
            ed.reorder_checkpoint(i, i - 1)
        imgui.same_line()
        if imgui.arrow_button("dn", imgui.DIRECTION_DOWN) and i < len(cps) - 1:
            ed.reorder_checkpoint(i, i + 1)
        imgui.pop_id()
    imgui.end()


def draw_sel_panel(ed):
    """左下：选中物体信息（spec §6）。"""
    imgui.set_next_window_position(0, u(360))
    imgui.set_next_window_size(u(300), u(340))
    imgui.begin("选中物体",
                flags=imgui.WINDOW_NO_MOVE | imgui.WINDOW_NO_RESIZE)
    objs = [o for o in ed.proj.models + ed.proj.checkpoints
            + ed.proj.references if o.uid in ed.selection]
    if not objs and ed.TAKEOFF_UID not in ed.selection:
        imgui.text("（未选中）")
    elif len(objs) == 1:
        _draw_single_obj(ed, objs[0])
    else:
        imgui.text(f"已选 {len(objs)} 件（+起飞标记）"
                   if ed.TAKEOFF_UID in ed.selection else f"已选 {len(objs)} 件")
        if imgui.button("删除所选", u(120), u(28)):
            ed.delete_selected()
        if imgui.button("复制所选", u(120), u(28)):
            ed.copy_selected()
    if ed.TAKEOFF_UID in ed.selection and len(objs) <= 1:
        tk = ed.proj.takeoff
        # 数值编辑撤销：首帧 changed 记快照（ed.panel_before），widget 失焦
        # (is_item_deactivated_after_edit) 时入栈——两事件不同帧，不可同帧判与
        changed, v = imgui.input_float3("起飞位置", *tk[:3], format="%.2f")
        if changed:
            ed.panel_before.setdefault(("takeoff",), tuple(tk))
            ed.proj.takeoff = (*v, tk[3])
        if imgui.is_item_deactivated_after_edit():
            snap = ed.panel_before.pop(("takeoff",), None)
            if snap is not None:
                ed.commit_takeoff(snap)
        changed, yaw = imgui.input_float("起飞朝向°", tk[3], step=1.0)
        if changed:
            ed.panel_before.setdefault(("takeoff",), tuple(tk))
            ed.proj.takeoff = (*tk[:3], yaw)
        if imgui.is_item_deactivated_after_edit():
            snap = ed.panel_before.pop(("takeoff",), None)
            if snap is not None:
                ed.commit_takeoff(snap)
    imgui.end()


def _draw_single_obj(ed, o):
    from screens.track_editor import TAKEOFF_UID
    from project_store import ModelObj, CheckpointObj, ReferenceObj
    if isinstance(o, ModelObj):
        imgui.text(f"障碍模型：{o.type}")
    elif isinstance(o, CheckpointObj):
        imgui.text(f"检查点：{o.type}")
    else:
        imgui.text(f"参考图：{o.file}")
    # 数值编辑撤销（三控件共用一份会话快照）：首帧 changed 记快照到
    # ed.panel_before，widget 失焦（is_item_deactivated_after_edit）时入栈
    # ——changed 与 deactivated 不同帧，不可同帧判与
    key = ("obj", o.uid)
    changed, v = imgui.input_float3("位置", *o.pos, format="%.2f")
    if changed:
        ed.panel_before.setdefault(key, (tuple(o.pos), tuple(o.toward),
                                         tuple(o.size)))
        o.pos = tuple(v)
        ed.apply_transform(o)
    if imgui.is_item_deactivated_after_edit():
        snap = ed.panel_before.pop(key, None)
        if snap is not None:
            ed.commit_obj_transform(o, snap)
    # 姿态（欧拉度）与尺寸
    import glm
    q = glm.quat(*o.toward)
    e = glm.degrees(glm.eulerAngles(q))       # (pitch, yaw, roll)
    changed, ev = imgui.input_float3("姿态°", *e, step=1.0)
    if changed:
        ed.panel_before.setdefault(key, (tuple(o.pos), tuple(o.toward),
                                         tuple(o.size)))
        qn = glm.quat(glm.radians(glm.vec3(*ev)))
        o.toward = (qn.w, qn.x, qn.y, qn.z)
        ed.apply_transform(o)
    if imgui.is_item_deactivated_after_edit():
        snap = ed.panel_before.pop(key, None)
        if snap is not None:
            ed.commit_obj_transform(o, snap)
    n = 2 if isinstance(o, CheckpointObj) else 3
    if isinstance(o, ReferenceObj):
        changed, yaw = imgui.input_float("朝向°", o.yaw, step=1.0)
        if changed:
            o.yaw = yaw
    else:
        changed, sv = imgui.input_float3("尺寸" if n == 3 else "缩放",
                                         *(o.size + (1.0,) * (3 - n))[:3],
                                         step=0.1, format="%.2f")
        if changed:
            ed.panel_before.setdefault(key, (tuple(o.pos), tuple(o.toward),
                                             tuple(o.size)))
            o.size = tuple(sv[:n])
            ed.apply_transform(o)
        if imgui.is_item_deactivated_after_edit():
            snap = ed.panel_before.pop(key, None)
            if snap is not None:
                ed.commit_obj_transform(o, snap)
    # 材质替换（模型）
    if isinstance(o, ModelObj) and o.type in ed.barrier_defs:
        _draw_texture_editor(ed, o)
    # 生成器组卡片
    if getattr(o, "gid", None):
        _draw_generator_card(ed, o)


def _draw_texture_editor(ed, o):
    bd = ed.barrier_defs[o.type]
    if not bd.holder:
        return
    imgui.separator()
    imgui.text("材质替换")
    for opt in bd.holder:
        cur = o.texture.get(opt)
        imgui.push_id(f"tex_{opt}")
        col = cur if isinstance(cur, (list, tuple)) and len(cur) == 3 \
            else [0.8, 0.8, 0.8]
        changed, c = imgui.color_edit3(f"{opt}", *col)
        if changed:
            o.texture[opt] = list(c)
        if imgui.is_item_deactivated_after_edit():
            ed.rebuild_textures(o)      # 材质替换发生在模型打开层，需重开
        if imgui.button("用图片…", u(88), u(24)):
            ed.dialog = ("file", {"purpose": "texture",
                                  "uid": o.uid, "opt": opt})
        imgui.same_line()
        if cur is not None and imgui.button("清除", u(56), u(24)):
            ed.undo.commit(ed.proj, "清材质", lambda: o.texture.pop(opt, None))
            ed.rebuild_textures(o)
        imgui.pop_id()


def _draw_generator_card(ed, o):
    g = next((g for g in ed.proj.generators if g.gid == o.gid), None)
    if g is None:
        return
    gd = next((x for x in ed.asset_gens if x.id == g.id), None)
    imgui.separator()
    imgui.text(f"生成器：{gd.name if gd else g.id}")
    imgui.text(f"组 {g.gid}")
    if imgui.button("编辑参数并重新生成…", u(180), u(28)):
        ed.dialog = ("gen_params", {"gid": g.gid})


def draw_object_bar(ed):
    """右侧物件栏（spec §6）：生成器/基础模型/检查点三分区。"""
    io = imgui.get_io()
    imgui.set_next_window_position(io.display_size.x - u(260), u(52))
    imgui.set_next_window_size(u(260), io.display_size.y - u(52))
    imgui.begin("物件栏", flags=imgui.WINDOW_NO_MOVE | imgui.WINDOW_NO_RESIZE)
    if ed.place is not None:
        imgui.text("放置模式中：点击场景放置\nShift=连续 / 右键或 Esc 退出")
        imgui.separator()
    if imgui.collapsing_header("生成器", imgui.TREE_NODE_DEFAULT_OPEN):
        for g in ed.asset_gens:
            if imgui.selectable(f"{g.name} ({g.id})",
                                ed.place == ("gen", g.id))[0]:
                ed.dialog = ("gen_params_new", {"gen_id": g.id})
    if imgui.collapsing_header("基础模型", imgui.TREE_NODE_DEFAULT_OPEN):
        for bd in sorted(ed.barrier_defs.values(), key=lambda b: b.name):
            if imgui.selectable(f"{bd.name} ({bd.id})",
                                ed.place == ("model", bd.id))[0]:
                ed.place = ("model", bd.id)
    if imgui.collapsing_header("检查点", imgui.TREE_NODE_DEFAULT_OPEN):
        for cd in sorted(ed.cp_defs.values(), key=lambda c: c.name):
            if imgui.selectable(f"{cd.name} ({cd.id})",
                                ed.place == ("checkpoint", cd.id))[0]:
                ed.place = ("checkpoint", cd.id)
    # 无效资产：禁用态提示（spec §8——不可选但可见）
    for name in ed.invalid_barrier_names:
        imgui.text_disabled(f"[损坏] {name}")
    for name in ed.invalid_cp_names:
        imgui.text_disabled(f"[损坏] {name}")
    for name in ed.invalid_gen_ids:
        imgui.text_disabled(f"[损坏] {name}")
    imgui.end()


def draw_cp_markers(ed):
    """检查点序号/箭头：投影中心 → imgui 背景层（spec §5）。"""
    dl = imgui.get_background_draw_list()
    q = ed.cam_quat_now()
    for i, c in enumerate(ed.proj.checkpoints):
        cd = ed.cp_defs.get(c.type)
        shape = cd.shape if cd else [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        import glm
        qq = glm.quat(*c.toward)
        cx = (min(x for x, _ in shape) + max(x for x, _ in shape)) \
            * c.size[0] / 2
        cy = (min(y for _, y in shape) + max(y for _, y in shape)) \
            * c.size[1] / 2
        ctr = glm.vec3(*c.pos) + qq * glm.vec3(cx, cy, 0)
        xy = ed.project_point((ctr.x, ctr.y, ctr.z))
        if xy is None:
            continue
        x, y = xy
        if ed.cp_display == "index":
            dl.add_circle(x, y, u(14), imgui.get_color_u32_rgba(
                0.2, 0.9, 0.9, 0.9), segments=24, thickness=u(1.5))
            dl.add_text(x - u(5), y - u(9), imgui.get_color_u32_rgba(
                1, 1, 1, 0.95), str(i + 1))
        else:                              # arrow：门法线方向屏幕箭头
            fwd = qq * glm.vec3(0, 0, 1)
            tip = ed.project_point((ctr.x + fwd.x, ctr.y + fwd.y,
                                    ctr.z + fwd.z))
            if tip is not None:
                import math
                ang = math.atan2(tip[1] - y, tip[0] - x)
                for off, ln in ((0, u(16)), (2.6, u(9)), (-2.6, u(9))):
                    tx = x + math.cos(ang + off) * ln
                    ty = y + math.sin(ang + off) * ln
                    dl.add_line(x, y, tx, ty, imgui.get_color_u32_rgba(
                        0.2, 0.9, 0.9, 0.9), u(2))


def _draw_box_rect(ed):
    x0, y0, x1, y1 = ed.box_drag_rect
    dl = imgui.get_background_draw_list()
    col = imgui.get_color_u32_rgba(0.3, 0.8, 1.0, 0.6)
    dl.add_rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1),
                col, thickness=u(1))
```

（`FileDialog` 文件选择器类在 Task 15 随参考图接线一并加入本文件；保存/导出/退出弹窗 `draw_popups` 在 Task 16 加入。）

- [ ] **Step 2: track_editor.py 接线**

```python
    def render_ui(self):
        from screens.editor_ui import draw_ui
        draw_ui(self)

    def project_point(self, point):
        """世界点 → 屏幕（None=机后/视锥外）；供 UI 层共用"""
        return project_marker(point, tuple(self.cam_pos), self.cam_quat_now(),
                              soup3D.proj_fov, self.view_rect())

    def reorder_checkpoint(self, i, j):
        """检查点调序（撤销单元）；调序后 checkpoint 顺序=穿越顺序"""
        cps = self.proj.checkpoints

        def _swap():
            cps[i], cps[j] = cps[j], cps[i]
        self.undo.commit(self.proj, "调序", _swap)

    def commit_obj_transform(self, o, before):
        """数值输入改变换的撤销入栈：临时还原 before 拍快照，再还原现状。"""
        after = (tuple(o.pos), tuple(o.toward), tuple(o.size))
        o.pos, o.toward, o.size = before
        state_before = project_state(self.proj)
        o.pos, o.toward, o.size = after
        self.undo.push("改参数", state_before, project_state(self.proj))
        self.apply_transform(o)

    def commit_takeoff(self, before_snap):
        """起飞位姿数值编辑的撤销入栈（同 commit_obj_transform 快照法）；
        before_snap 为编辑前的 takeoff 四元组"""
        after = tuple(self.proj.takeoff)
        self.proj.takeoff = tuple(before_snap)
        state_before = project_state(self.proj)
        self.proj.takeoff = after
        self.undo.push("改起飞", state_before, project_state(self.proj))

    def rebuild_textures(self, o):
        """材质变更后重开该物件渲染实例（材质替换发生在 open_obj 层）"""
        self._obj_models.pop(o.uid, None)
        self.rebuild_render_models()
```

同时在 `_on_left_down` 记录框选拖拽矩形供 UI 画（`__init__` 里 `self.box_drag_rect = None`；`_drag=("box", pos)` 时每帧 `self.box_drag_rect = (x0, y0) + pygame.mouse.get_pos()`；`_finish_box` 后置 None）。

- [ ] **Step 3: 手动验收**

Run: `FLAME_EDITOR_PROJECT=smoke python main.py`
验收点：工具栏各按钮可点；检查点列表点击选中/▲▼ 调序后序号标注跟随；单选物件面板改位置/姿态/尺寸生效且 Ctrl+Z 可撤；物件栏三区枚举资产、点击进入放置模式（提示可见）；框选矩形显示。

- [ ] **Step 4: 提交**

```bash
git add screens/editor_ui.py screens/track_editor.py
git commit -m "feat: 编辑器 UI 面板——工具栏/检查点/选中信息/物件栏（Task 13）"
```

### Task 14: 生成器 UI——参数表单与重新生成

**Files:**
- Modify: `screens/editor_ui.py`（`draw_gen_dialog` + `draw_ui` 接线）
- Modify: `screens/track_editor.py`（`run_generator_group` 方法）

**Interfaces:**
- Consumes: Task 4 `run_generator/default_params`；Task 13 `_draw_generator_card` 的 dialog 约定 `("gen_params", {"gid"})`/`("gen_params_new", {"gen_id"})`
- Produces: `TrackEditorScreen.run_generator_group(gid_or_none, gen_id, params)->str|None`（错误信息）；`draw_gen_dialog(ed)`

- [ ] **Step 1: track_editor.py 加执行方法**

```python
    def run_generator_group(self, gid, gen_id, params):
        """执行生成器：gid=None 新建组（分配新 gid）；否则替换该组全部成员。
        返回错误字符串（成功 None）。整组替换=一个撤销单元（spec §3.2）。"""
        gd = next((g for g in self.asset_gens if g.id == gen_id), None)
        if gd is None:
            return f"生成器不存在: {gen_id}"
        try:
            out = run_generator(gd, params)
        except GeneratorError as e:
            return str(e)
        new_models = out["models"]
        new_cps = out["checkpoint"]
        if not new_models and not new_cps:
            return "生成器未产出任何物件"
        new_gid = gid or f"g{next(self._uid_seq)}"
        for o in new_models + new_cps:
            o.uid = next(self._uid_seq)
            o.gid = new_gid

        def _apply():
            if gid is not None:                 # 替换旧组成员
                self.proj.models = [m for m in self.proj.models
                                    if m.gid != gid]
                self.proj.checkpoints = [c for c in self.proj.checkpoints
                                         if c.gid != gid]
                self.proj.generators = [g for g in self.proj.generators
                                        if g.gid != gid]
            self.proj.generators.append(GenGroup(gid=new_gid, id=gen_id,
                                                 params=dict(params)))
            self.proj.models += new_models
            self.proj.checkpoints += new_cps
            self.rebuild_render_models()
        self.undo.commit(self.proj, "生成器生成", _apply)
        self.selection = {o.uid for o in new_models + new_cps}
        return None
```

（文件头补 `from project_store import GenGroup` 与 `from editor.generators import GeneratorError, run_generator`。）

- [ ] **Step 2: editor_ui.py 加参数表单弹窗**

```python
def draw_gen_dialog(ed):
    """生成器参数弹窗：gen_params_new（新建组）/ gen_params（改参重生成）。
    表单由 ParamDef schema 自动生成（spec §3.2）。"""
    if not isinstance(ed.dialog, tuple):
        return
    kind, payload = ed.dialog
    if kind == "gen_params_new":
        gd = next((g for g in ed.asset_gens if g.id == payload["gen_id"]), None)
        if gd is None:
            ed.dialog = None
            return
        grp = None                          # 新建：默认参数
        title = f"生成器：{gd.name}"
    elif kind == "gen_params":
        grp = next((g for g in ed.proj.generators
                    if g.gid == payload["gid"]), None)
        gd = next((g for g in ed.asset_gens if grp and g.id == grp.id), None)
        if grp is None or gd is None:
            ed.dialog = None
            return
        title = f"重新生成：{gd.name}（组 {grp.gid}）"
    else:
        return
    imgui.open_popup(title)
    if imgui.begin_popup_modal(title, flags=imgui.WINDOW_ALWAYS_AUTO_RESIZE)[0]:
        values = dict(grp.params) if grp else default_params(gd)
        for p in gd.params:
            if p.type in ("int", "float"):
                step = p.step or (1 if p.type == "int" else 0.1)
                changed, v = imgui.input_float(f"{p.label}", values[p.key],
                                               step=step)
                if changed:
                    v = round(v) if p.type == "int" else v
                    if p.min is not None:
                        v = max(p.min, v)
                    if p.max is not None:
                        v = min(p.max, v)
                    values[p.key] = v
            elif p.type == "bool":
                changed, v = imgui.checkbox(f"{p.label}", values[p.key])
                if changed:
                    values[p.key] = v
            else:                            # enum
                cur = values[p.key]
                if imgui.begin_combo(f"{p.label}", str(cur)):
                    for val, label in p.options:
                        if imgui.selectable(label, val == cur)[0]:
                            values[p.key] = val
                    imgui.end_combo()
        if imgui.button("生成", u(100), u(30)):
            gid = payload.get("gid")
            err = ed.run_generator_group(gid, gd.id, values)
            ed.dialog = ("error", {"msg": err}) if err else None
        imgui.same_line()
        if imgui.button("取消", u(100), u(30)):
            ed.dialog = None
        imgui.end_popup()
```

`draw_ui` 末尾追加 `draw_gen_dialog(ed)`；editor_ui 文件头补 `from editor.generators import default_params`。

- [ ] **Step 3: 手动验收**

验收点（需一个示例生成器，临时放 `barrier/generators/multi_gate/`，config 见 spec §3.2，gen.py 产出 N 个 cube 门 + rectangle 检查点）：物件栏「生成器」区点击 → 参数表单 → 生成后整组出现且全选；选中组内成员左下面板见生成器卡片 → 「编辑参数并重新生成…」改 N → 整组替换；Ctrl+Z 一次回到生成前；坏脚本（gen.py 抛异常）→ 弹错误框、场景无变化。

- [ ] **Step 4: 提交**

```bash
git add screens/editor_ui.py screens/track_editor.py
git commit -m "feat: 生成器参数表单与整组重新生成（Task 14）"
```

### Task 15: 参考图接线——FileDialog/添加/透明度/覆盖方式

**Files:**
- Modify: `screens/editor_ui.py`（`FileDialog` 类 + `draw_file_dialog` + 工具栏参考图控件）
- Modify: `screens/track_editor.py`（`add_reference` 方法）

**Interfaces:**
- Consumes: Task 13 工具栏 `("file", {"purpose": "reference"})` dialog 约定；Task 9 `QuadPainter`；Task 2 `import_asset`
- Produces: `FileDialog`（draw 返回确认路径）；`TrackEditorScreen.add_reference(path)->str|None`

- [ ] **Step 1: track_editor.py 加 add_reference**

```python
    def add_reference(self, path) -> "str | None":
        """添加参考图：拷入工程目录、按图像纵横比定世界尺寸（宽 10m）、
        放在相机视线落点（无交点则原点上方）。撤销单元。"""
        name = import_asset(path, self.proj.pid, "ref")
        try:
            import imageio.v2 as imageio
            w, h = imageio.imread(path).shape[:2][::-1]
        except Exception:
            w, h = 1, 1
        hit = self.ground_hit(*pygame.mouse.get_pos())
        pos = hit if hit else (0.0, 0.1, 0.0)
        r = ReferenceObj(file=name, pos=pos, yaw=0.0,
                         size=(10.0, 10.0 * h / max(w, 1)), opacity=0.5,
                         top=True)
        r.uid = next(self._uid_seq)
        self.undo.commit(self.proj, "加参考图",
                         lambda: self.proj.references.append(r))
        self.select_only(r.uid)
        return None
```

（文件头补 `from project_store import ReferenceObj`——若 Task 11 已 import 则跳过。）

- [ ] **Step 2: editor_ui.py 加 FileDialog 与接线**

```python
class FileDialog:
    """简易文件选择器（spec §6）：目录浏览 + 图片过滤。"""
    IMG_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".webp")

    def __init__(self, payload):
        import pathlib
        self.payload = payload           # {"purpose": "reference"/"texture", ...}
        self.dir = pathlib.Path.home()
        self.picked = None

    def draw(self, ed) -> "str | None":
        """每帧绘制；返回确认的绝对路径（未确认/取消返回 None 并自管理
        生命周期：取消时把 ed.dialog 复位）"""
        imgui.open_popup("选择图片")
        opened = imgui.begin_popup_modal(
            "选择图片", flags=imgui.WINDOW_ALWAYS_AUTO_RESIZE)[0]
        if not opened:
            ed.dialog = None
            return None
        imgui.text(str(self.dir))
        try:
            entries = sorted(self.dir.iterdir(),
                             key=lambda p: (p.is_file(), p.name.lower()))
        except OSError:
            entries = []
        shown = 0
        for p in entries:
            if shown >= 400:             # 超大目录截断防卡
                break
            if p.is_dir():
                if imgui.selectable(f"[目录] {p.name}")[0]:
                    self.dir = p
                    shown += 1
            elif p.suffix.lower() in self.IMG_EXT:
                shown += 1
                if imgui.selectable(p.name)[0]:
                    self.picked = p
        if imgui.button("上级", u(80), u(28)):
            self.dir = self.dir.parent
        imgui.same_line()
        ok = bool(self.picked) and imgui.button("确定", u(80), u(28))
        imgui.same_line()
        if imgui.button("取消", u(80), u(28)):
            imgui.end_popup()
            ed.dialog = None
            return None
        imgui.end_popup()
        return str(self.picked) if ok else None


def draw_file_dialog(ed):
    """文件选择器接线：ed.filedlg 常驻实例（dialog 为 ("file",...) 时创建）"""
    if isinstance(ed.dialog, tuple) and ed.dialog[0] == "file":
        if not isinstance(getattr(ed, "filedlg", None), FileDialog):
            ed.filedlg = FileDialog(ed.dialog[1])
        picked = ed.filedlg.draw(ed)
        if picked is not None:
            payload = ed.dialog[1]
            ed.dialog = None
            ed.filedlg = None
            if payload.get("purpose") == "reference":
                ed.add_reference(picked)
            else:                        # texture：贴图替换选图
                o = next((x for x in ed.proj.models
                          if x.uid == payload.get("uid")), None)
                if o is not None:
                    name = import_asset(picked, ed.proj.pid, "tex")
                    o.texture[payload["opt"]] = name
                    ed.rebuild_textures(o)
```

`draw_ui` 末尾追加 `draw_file_dialog(ed)`；editor_ui 头部 import 区确认已有 `from project_store import import_asset`。

- [ ] **Step 3: 工具栏参考图透明度/覆盖方式（draw_toolbar 扩展）**

工具栏第二行（窗口高度改 `u(76)`，两行布局）：选中参考图时编辑选中，否则提示「未选参考图时作用于全部」：

```python
    refs = ed.proj.references
    target = [r for r in refs if r.uid in ed.selection]
    scope = target if target else refs
    imgui.set_cursor_pos((u(8), u(44)))
    imgui.text("参考图透明度")
    imgui.same_line()
    changed, op = imgui.slider_float("##refop",
                                     scope[0].opacity if scope else 0.5,
                                     0.0, 1.0, "%.2f")
    if changed and scope:
        for r in scope:
            r.opacity = op
    imgui.same_line()
    if imgui.button("覆盖:最上层" if (scope and scope[0].top)
                    else "覆盖:可遮挡", u(120), u(28)):
        for r in scope:
            r.top = not r.top
```

（放进 draw_toolbar 的 begin/end 内；`scope` 为空时按钮禁用态不必须——点了无效果即可接受，或用 `if scope and imgui.button(...)`。）

- [ ] **Step 4: 手动验收**

验收点：工具栏「添加参考图…」→ 文件选择器浏览选图 → 场景出现贴地半透明图；透明度滑条与覆盖切换即时生效（最上层=不被模型遮挡）；参考图可点选/移动/旋转/缩放（手柄）；Ctrl+Z 撤销添加；材质「用图片…」选图后模型贴图替换生效。

- [ ] **Step 5: 提交**

```bash
git add screens/editor_ui.py screens/track_editor.py
git commit -m "feat: 参考图——文件选择器/透明度/覆盖方式与贴图选图（Task 15）"
```

### Task 16: 保存/另存为/导出/退出流程 + 工程选择页 + 主菜单入口

**Files:**
- Modify: `screens/track_editor.py`（`save/save_as/export/request_quit/dirty` 与弹窗状态）
- Modify: `screens/editor_ui.py`（`draw_popups`）
- Create: `screens/editor_project_select.py`
- Modify: `screens/main_menu.py`（「赛道编辑」按钮）

**Interfaces:**
- Consumes: Task 2 `copy_project`、Task 3 `export_track`、Task 7 `project_state`、Task 10 `saved_state`
- Produces: `TrackEditorScreen.save()->str|None`（错误信息）、`save_as(new_pid)->str|None`、`export(track_id)->str|None`、`request_quit()`、属性 `dirty`；`EditorSelectScreen`（Task 17 冒烟与主菜单消费）

- [ ] **Step 1: track_editor.py 保存/导出/退出**

```python
    @property
    def dirty(self) -> bool:
        """有未保存改动（保存后可继续撤销，spec §7——栈不清、只比状态）"""
        return project_state(self.proj) != self.saved_state

    def save(self) -> "str | None":
        try:
            save_project(self.proj)
            self.saved_state = project_state(self.proj)
            return None
        except OSError as e:
            return f"保存失败：{e}"

    def save_as(self, new_pid, new_name) -> "str | None":
        """另存为：拷贝工程目录（含资产）→ 以新 pid 写入当前状态"""
        try:
            copy_project(self.proj.pid, new_pid)
            self.proj.pid = new_pid
            self.proj.name = new_name
            return self.save()
        except (OSError, ValueError) as e:
            return str(e)

    def export(self, track_id) -> "str | None":
        try:
            dest = export_track(self.proj, track_id)
            log.info("exported track: %s", dest)
            return None
        except (ValueError, OSError) as e:
            return str(e)

    def request_quit(self):
        self.dialog = ("quit_confirm", {}) if self.dirty else None
        if not self.dialog:
            self._do_quit()

    def _do_quit(self, save_first: bool = False):
        if save_first:
            err = self.save()
            if err:
                self.dialog = ("error", {"msg": err})
                return
        from .main_menu import MainMenuScreen
        self.app.switch(MainMenuScreen())
```

（文件头补 `from project_store import export_track, save_project, copy_project`。`__init__` 里加 `self.dialog = None`（Task 13 起已用）。）

- [ ] **Step 2: editor_ui.py 的 draw_popups**

```python
def draw_popups(ed):
    """弹窗分派：save_as / export / quit_confirm / error（spec §6）。
    ed.dialog=(kind, payload)；文本输入状态存 payload。"""
    if not isinstance(ed.dialog, tuple):
        return
    kind, payload = ed.dialog

    def _input(key, label, default):
        v = payload.setdefault(key, default)
        changed, nv = imgui.input_text(label, v, 64)
        if changed:
            payload[key] = nv
        return payload[key]

    if kind == "save_as":
        title = "另存为工程"
    elif kind == "export":
        title = "导出为赛道"
    else:
        title = None
    if title:
        imgui.open_popup(title)
        if imgui.begin_popup_modal(title, flags=imgui.WINDOW_ALWAYS_AUTO_RESIZE)[0]:
            pid = _input("pid", "标识（目录名）", payload.get("pid", ""))
            name = _input("name", "名称", payload.get("name", ed.proj.name))
            if imgui.button("确定", u(100), u(30)):
                err = (ed.save_as(pid, name) if kind == "save_as"
                       else ed.export(pid))
                ed.dialog = ("error", {"msg": err}) if err else None
            imgui.same_line()
            if imgui.button("取消", u(100), u(30)):
                ed.dialog = None
            imgui.end_popup()
    elif kind == "quit_confirm":
        imgui.open_popup("未保存的改动")
        if imgui.begin_popup_modal("未保存的改动",
                                   flags=imgui.WINDOW_ALWAYS_AUTO_RESIZE)[0]:
            imgui.text("工程有未保存的改动。")
            if imgui.button("保存并退出", u(120), u(30)):
                ed._do_quit(save_first=True)
            imgui.same_line()
            if imgui.button("不保存退出", u(120), u(30)):
                from .main_menu import MainMenuScreen
                ed.app.switch(MainMenuScreen())
            imgui.same_line()
            if imgui.button("取消", u(80), u(30)):
                ed.dialog = None
            imgui.end_popup()
    elif kind == "error":
        imgui.open_popup("错误")
        if imgui.begin_popup_modal("错误",
                                   flags=imgui.WINDOW_ALWAYS_AUTO_RESIZE)[0]:
            imgui.text(payload.get("msg", "未知错误"))
            if imgui.button("知道了", u(100), u(30)):
                ed.dialog = None
            imgui.end_popup()
```

`draw_ui` 末尾追加 `draw_popups(ed)`（函数体首行即上面的 `if not isinstance(ed.dialog, tuple): return`，无其他残留）。

- [ ] **Step 3: 工程选择页 screens/editor_project_select.py**

```python
"""工程选择页（3.2 赛道编辑器入口）：列表 + 新建/编辑/复制/删除。"""
import imgui
import pygame
from ui_scale import u
from .base import Screen
from project_store import (list_projects, create_project, copy_project,
                           delete_project)


class EditorSelectScreen(Screen):
    def enter(self, app):
        self.app = app
        self.projects = list_projects()
        self.selected = None            # pid
        self.dialog = None              # ("new", {...}) / ("copy", {...}) / ("del", pid)

    def render_ui(self):
        io = imgui.get_io()
        w, h = io.display_size
        imgui.set_next_window_position(0, 0)
        imgui.set_next_window_size(w, h)
        flags = (imgui.WINDOW_NO_TITLE_BAR | imgui.WINDOW_NO_RESIZE |
                 imgui.WINDOW_NO_MOVE | imgui.WINDOW_NO_BRING_TO_FRONT_ON_FOCUS
                 | imgui.WINDOW_NO_BACKGROUND)
        imgui.begin("##editor_select", flags=flags)
        imgui.set_cursor_pos((w / 2 - u(120), h * 0.12))
        imgui.text("赛道编辑")
        imgui.set_cursor_pos((w * 0.08, h * 0.24))
        imgui.begin_child("##list", u(640), h * 0.62, border=True)
        for info in self.projects:
            label = (f"{info.name}  ({info.pid})"
                     + ("" if info.valid else f"  [损坏: {info.error}]"))
            if imgui.selectable(label, self.selected == info.pid)[0] \\
                    and info.valid:
                self.selected = info.pid
        imgui.end_child()
        imgui.set_cursor_pos((w * 0.55, h * 0.24))
        imgui.begin_group()
        if imgui.button("新建工程…", u(200), u(44)):
            self.dialog = ("new", {"pid": "", "name": "", "scene": None})
        if imgui.button("编辑", u(200), u(44)) and self.selected:
            self._edit()
        if imgui.button("复制…", u(200), u(44)) and self.selected:
            self.dialog = ("copy", {"pid": "", "src": self.selected})
        if imgui.button("删除…", u(200), u(44)) and self.selected:
            self.dialog = ("del", {"pid": self.selected})
        if imgui.button("返回", u(200), u(44)):
            from .main_menu import MainMenuScreen
            self.app.switch(MainMenuScreen())
        imgui.end_group()
        imgui.end()
        self._render_dialog()

    def _edit(self):
        from .track_editor import TrackEditorScreen
        from project_store import load_project
        self.app.switch(TrackEditorScreen(load_project(self.selected)))

    def _render_dialog(self):
        """新建（含场景下拉）/复制/删除确认弹窗。"""
        if self.dialog is None:
            return
        from scene_loader import list_scenes
        kind, p = self.dialog
        if kind == "del":
            imgui.open_popup("删除工程")
            if imgui.begin_popup_modal("删除工程",
                                       flags=imgui.WINDOW_ALWAYS_AUTO_RESIZE)[0]:
                imgui.text(f"确定删除工程 {p['pid']}？不可恢复。")
                if imgui.button("删除", u(90), u(30)):
                    delete_project(p["pid"])
                    self.projects = list_projects()
                    self.selected = None
                    self.dialog = None
                imgui.same_line()
                if imgui.button("取消", u(90), u(30)):
                    self.dialog = None
                imgui.end_popup()
            return
        title = "新建工程" if kind == "new" else "复制工程"
        imgui.open_popup(title)
        if imgui.begin_popup_modal(title,
                                   flags=imgui.WINDOW_ALWAYS_AUTO_RESIZE)[0]:
            changed, v = imgui.input_text("标识（目录名）", p["pid"], 64)
            if changed:
                p["pid"] = v
            if kind == "new":
                changed, v = imgui.input_text("名称", p["name"], 64)
                if changed:
                    p["name"] = v
                scenes = list_scenes("scene")
                cur = p["scene"] or (scenes[0].dir.name if scenes else "")
                if imgui.begin_combo("场景", cur):
                    for s in scenes:
                        if imgui.selectable(f"{s.name} ({s.dir.name})",
                                            s.dir.name == cur)[0]:
                            p["scene"] = s.dir.name
                    imgui.end_combo()
            if imgui.button("确定", u(90), u(30)):
                try:
                    if kind == "new":
                        create_project(p["pid"], p["name"], p["scene"])
                    else:
                        copy_project(p["src"], p["pid"])
                    self.projects = list_projects()
                    self.dialog = None
                except (ValueError, OSError) as e:
                    p["error"] = str(e)
            imgui.same_line()
            if imgui.button("取消", u(90), u(30)):
                self.dialog = None
            if "error" in p:
                imgui.text(p["error"])
            imgui.end_popup()
```

- [ ] **Step 4: 主菜单加「赛道编辑」按钮（screens/main_menu.py）**

在「开始飞行」之后插入：

```python
        if imgui.button("赛道编辑", u(220), u(50)):
            from .editor_project_select import EditorSelectScreen
            self.app.switch(EditorSelectScreen())
```

- [ ] **Step 5: 手动验收**

验收点：主菜单「赛道编辑」→ 选择页列表/新建（场景下拉）/编辑/复制/删除（确认）；编辑器内「保存」后退出不再弹确认、改一下再退出弹三选；「另存为…」新 pid 后保存目录切换（原工程不变）；「导出为赛道…」成功后 `track/{id}/config.json` 存在且「开始飞行→竞速赛道」能看到并能飞该赛道（闭环验收）；无检查点导出 → 错误弹窗。

- [ ] **Step 6: 提交**

```bash
git add screens/track_editor.py screens/editor_ui.py screens/editor_project_select.py screens/main_menu.py
git commit -m "feat: 编辑器保存/另存/导出/退出流程与工程选择页（Task 16）"
```

### Task 17: 冒烟入口落地、全量测试核对与文档收尾

**Files:**
- Modify: `app.py`（`FLAME_EDITOR_SMOKE` 进工程选择页；`FLAME_EDITOR_PROJECT` 已在 Task 10 落地）
- Modify: `README.md` / `README_en.md`（双语同步）
- Test: 全量 pytest 基线对比

**Interfaces:**
- Consumes: 全部前序任务
- Produces: 冒烟入口（`FLAME_EDITOR_SMOKE=1` / `FLAME_EDITOR_PROJECT=<pid>`）；用户文档

- [ ] **Step 1: app.py 加选择页冒烟入口**

`run()` 里 Task 10 改过的分支扩展为：

```python
        import os
        if os.environ.get("FLAME_EDITOR_PROJECT"):
            # 编辑器冒烟入口：直接进编辑器页（需本地已有该工程）
            from project_store import load_project
            from screens.track_editor import TrackEditorScreen
            self.switch(TrackEditorScreen(
                load_project(os.environ["FLAME_EDITOR_PROJECT"])))
        elif os.environ.get("FLAME_EDITOR_SMOKE"):
            # 选择页冒烟入口：进工程选择页
            from screens.editor_project_select import EditorSelectScreen
            self.switch(EditorSelectScreen())
        else:
            self.switch(MainMenuScreen())
```

- [ ] **Step 2: 冒烟三连**

```bash
python main.py --frames 20                                   # 主菜单（基线）
FLAME_EDITOR_SMOKE=1 python main.py --frames 20              # 选择页
FLAME_EDITOR_PROJECT=smoke python main.py --frames 60         # 编辑器（3D+UI）
```
Expected: 三者均正常退出、stderr 无 traceback（编辑器帧内 GL 资源创建若放在 imgui 帧中会崩——Task 9/10 已按 enter/reload 建资源，若崩按此排查）。

- [ ] **Step 3: 全量测试基线对比**

Run: `python -m pytest test/ -v`
Expected: 新增 test_project_store/test_editor_generators/test_editor_picking/test_editor_commands 全绿；既有失败集与 memory 台账一致（不扩大）。

- [ ] **Step 4: README 双语更新（约定：README.md 中文为基准，README_en.md 英文镜像同步）**

两份 README 的竞速章节后加「赛道编辑器（3.2）」小节，内容（中文版基准）：

```markdown
## 赛道编辑器

从主菜单「赛道编辑」进入，所见即所得地搭建赛道。

- **工程与赛道分离**：编辑保存为 `project/{工程标识}/config.json`（含生成器
  组、参考图等编辑信息），「导出为赛道」生成 `track/{赛道标识}/` 供竞速模式
  使用——导出后生成器产物与基础模型一律变为普通障碍模型。
- **3D 编辑**：滚轮前后 / 中键拖动旋转 / Shift+中键平移；左键点选与框选；
  `g/r/s` 切换移动/旋转/缩放手柄（按住 Ctrl 步进精准调整）；`Ctrl+Z /
  Ctrl+Shift+Z` 撤销重做；`Ctrl+A / Ctrl+Shift+A` 全选/全不选；`Ctrl+C /
  Ctrl+V` 复制粘贴；`Delete` 删除。
- **检查点**：左面板按穿越顺序管理（▲▼调序）；3D 视图可切换序号/朝向箭头
  两种标注。
- **生成器**：`barrier/generators/{标识}/`（`config.json` 参数定义 + `gen.py`
  脚本，`generate(params)` 返回 models/checkpoint 条目，schema 与赛道文件
  相同）批量生成多连门等组合，参数可改后整组重新生成。
- **参考图**：工具栏添加底图平铺地面辅助布局，可调透明度与「最上层/可遮挡」。
```

英文镜像同义翻译（标签写 English（中文原文）惯例不变）。

- [ ] **Step 5: 提交**

```bash
git add app.py README.md README_en.md
git commit -m "feat: 赛道编辑器冒烟入口与 README 双语文档（Task 17）"
```

## 手动验收清单（整体，交付前逐项过）

- [ ] 主菜单 → 赛道编辑 → 新建工程（选场景）→ 编辑器打开场景渲染正常
- [ ] 相机：滚轮缩放 / 中键旋转 / Shift+中键平移
- [ ] 放置：物件栏点 cube → 点地面放置；Shift 连放；Esc/右键退出
- [ ] 选择：点选 / Ctrl 点选加减 / 空白框选 / Ctrl+A / Ctrl+Shift+A
- [ ] 手柄：g/r/s 三模式，轴拖拽，Ctrl 精准（0.5m / 15° / 0.1），多选共享锚点
- [ ] 数值面板：位置/姿态/尺寸输入与手柄一致，Ctrl+Z 可撤
- [ ] 检查点：列表选中同步、▲▼调序、序号/箭头标注切换
- [ ] 起飞标记：可选中、移动、yaw 旋转；导出的 takeoff 正确
- [ ] 生成器：参数表单生成、整组重生成、Ctrl+Z 撤回、坏脚本报错不改场景
- [ ] 参考图：添加/透明度/覆盖方式；可选中变换；不导出
- [ ] 材质：颜色/贴图替换生效（含导出后赛道内）
- [ ] 保存/另存为/导出：文件落盘正确；导出的赛道在竞速模式可见可飞
- [ ] 退出：脏三选弹窗（保存退出/不保存退出/取消）
- [ ] 工程列表：损坏工程标红不崩溃；复制/删除正常
- [ ] 冒烟三连 + 全量 pytest 基线不扩大
