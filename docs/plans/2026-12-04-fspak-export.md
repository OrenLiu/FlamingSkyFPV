# 编辑器外部导出 .fspak 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 赛道编辑器「文件」菜单新增「另存为(外部)…」「导出为赛道(外部)…」，弹参数对话框把工程/赛道连同可选依赖（物件/生成器/场景）打包为外部 .fspak。

**Architecture:** `fspak/exporter.py` 通用打包器（条目清单→zip，白名单校验）+ `project_store.py` 两个收集函数（工程/赛道→条目清单）+ `editor_ui.py` 菜单项/弹窗/系统保存窗 + `track_editor.py` 薄方法。fspak 白名单扩 `project`。

**Tech Stack:** 纯标准库（zipfile/tempfile/subprocess/tkinter）+ 既有 imgui 模式。

**Spec:** `docs/specs/2026-12-04-fspak-export-design.md`（本计划从 spec 出发，执行者须同时读 spec）

## Global Constraints

- fspak/ 只准 import 标准库；project_store 不 import fspak（只产出清单）；screens → 两者单向（spec 第 6 节）
- 白名单扩为五目录：`("scene", "shader_packs", "track", "barrier", "project")`（spec 第 2 节）
- 代码注释一律中文；test/ 在 .gitignore（写了不提交）；提交信息 `feat:`/`fix:`/`docs:` 中文 + 尾行 `Co-Authored-By: Claude Code <noreply@anthropic.com>`
- 测试命令：`python -m pytest test/<文件> -v`

---

### Task 1: 白名单扩容 + 文档同步

**Files:**
- Modify: `fspak/inspect.py`（`WHITELIST_ROOTS` 一行）
- Modify: `docs/specs/2026-12-04-fspak-design.md`（§2 白名单四→五）
- Modify: `README.md`、`README_en.md`（扩展包小节补「工程」）
- Test: `test/test_fspak_inspect.py`（增例）

**Interfaces:**
- Consumes: 无
- Produces: `WHITELIST_ROOTS = ("scene", "shader_packs", "track", "barrier", "project")`（Task 2 exporter 依赖）

- [ ] **Step 1: 写失败测试**（追加到 test/test_fspak_inspect.py）

```python
def test_project_root_whitelisted(tmp_path):
    # 白名单扩容（spec 2026-12-04-fspak-export §2）：project/ 放行
    z = _make_zip(tmp_path / "p.fspak",
                  {"project/p1/project.json": b"{}"})
    plan = inspect_pak(z)
    assert plan.valid
    assert plan.name == "project/p1"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest test/test_fspak_inspect.py -v`
Expected: 新例 FAIL（越界），旧例全 PASS

- [ ] **Step 3: 改实现与文档**

`fspak/inspect.py` 的常量改为：

```python
# 唯一允许写入的数据根子目录（fspak-export spec 第 2 节白名单，含 project）
WHITELIST_ROOTS = ("scene", "shader_packs", "track", "barrier", "project")
```

`docs/specs/2026-12-04-fspak-design.md` §2 中「只允许落在 `scene/`、`shader_packs/`、
`track/`、`barrier/` 四个白名单目录下」改为「五个白名单目录（`scene/`、
`shader_packs/`、`track/`、`barrier/`、`project/`；2026-12-04 fspak-export 扩）」，
同段「四选一」字样若有一并改五选一。

README.md 扩展包小节（约 :79-81）「资源（场景/赛道/赛道门/着色器包）」改为
「资源（场景/赛道/赛道门/着色器包/工程）」；README_en.md 对应行
"scenes/tracks/gates/shader packs" 改为 "scenes/tracks/gates/shader packs/
projects"。

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest test/test_fspak_inspect.py test/test_fspak_install.py test/test_pak_screen.py -v`
Expected: 全 PASS

- [ ] **Step 5: 提交**

```bash
git add fspak/inspect.py docs/specs/2026-12-04-fspak-design.md README.md README_en.md
git commit -m "feat: fspak 白名单扩 project/ 目录（工程包装回）"
```

---

### Task 2: fspak/exporter.py 通用打包器

**Files:**
- Create: `fspak/exporter.py`
- Test: `test/test_fspak_exporter.py`

**Interfaces:**
- Consumes: `fspak.inspect.WHITELIST_ROOTS`
- Produces: `write_pak(dest_path: str, entries: list[tuple[str, str]]) -> None`（entries=[(绝对源路径, 包内相对路径)]；arcname 违规抛 ValueError；已存在覆盖）

- [ ] **Step 1: 写失败测试**

```python
"""test_fspak_exporter：通用打包器（fspak-export spec 第 3 节）。"""
import pytest

from fspak.exporter import write_pak
from fspak.inspect import inspect_pak


def _mk(src, files):
    """files: {相对路径: bytes}；返回 [(绝对路径, 相对路径)]"""
    out = []
    for rel, data in files.items():
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        out.append((str(p), rel))
    return out


def test_write_pak_roundtrip(tmp_path):
    src = tmp_path / "src"
    entries = _mk(src, {
        "scene/s1/config.json": b'{"name":"S"}',
        "barrier/generators/g1/gen.py": b"print(1)",
    })
    dest = tmp_path / "out.fspak"
    write_pak(str(dest), entries)
    plan = inspect_pak(str(dest))
    assert plan.valid
    assert sorted(plan.entries) == ["barrier/generators/g1/gen.py",
                                    "scene/s1/config.json"]
    assert plan.program_files == ["barrier/generators/g1/gen.py"]


def test_write_pak_rejects_bad_arcname(tmp_path):
    src = tmp_path / "src"
    entries = _mk(src, {"evil.txt": b"x"})
    with pytest.raises(ValueError):
        write_pak(str(tmp_path / "x.fspak"),
                  [(entries[0][0], "config/evil.txt")])
    assert not (tmp_path / "x.fspak").exists()      # 未落盘
    assert not (tmp_path / "x.fspak.fspak_tmp").exists()  # tmp 已清


def test_write_pak_overwrites_existing(tmp_path):
    src = tmp_path / "src"
    entries = _mk(src, {"scene/s/config.json": b"v1"})
    dest = tmp_path / "out.fspak"
    write_pak(str(dest), entries)
    _mk(src, {"scene/s/config.json": b"v2-longer"})
    write_pak(str(dest), entries)                    # 导出即最新：覆盖
    import zipfile
    with zipfile.ZipFile(dest) as zf:
        assert zf.read("scene/s/config.json") == b"v2-longer"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest test/test_fspak_exporter.py -v`
Expected: FAIL（ModuleNotFoundError: fspak.exporter）

- [ ] **Step 3: 写实现**

`fspak/exporter.py`：

```python
"""fspak 打包器：条目清单 → .fspak（spec 2026-12-04-fspak-export 第 3 节）。
纯通用——不知道工程结构；arcname 白名单校验防调用方拼出非法包。"""
import os
import zipfile

from .inspect import WHITELIST_ROOTS


def _arcname_ok(arcname: str) -> bool:
    """包内相对路径校验：正斜杠、无 ..//绝对/盘符/空段、首段在白名单。"""
    if "\\" in arcname or arcname.startswith("/"):
        return False
    if ":" in arcname.split("/")[0]:       # Windows 盘符（C:/…）
        return False
    parts = arcname.split("/")
    if any(p in ("", "..") for p in parts):
        return False
    return parts[0] in WHITELIST_ROOTS


def write_pak(dest_path: str, entries) -> None:
    """entries=[(绝对源路径, 包内相对路径)] → 压缩写 dest_path。
    先校验全部 arcname（违规抛 ValueError，零落盘）；写 .fspak_tmp 后
    os.replace 原子改名——目标已存在即覆盖（导出即最新）。失败清理 tmp。"""
    for _src, arc in entries:
        if not _arcname_ok(arc):
            raise ValueError(f"包内路径不在白名单目录内: {arc}")
    tmp = dest_path + ".fspak_tmp"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            for src, arc in entries:
                zf.write(src, arc)
        os.replace(tmp, dest_path)
    except BaseException:
        # 半写 tmp 不留残骸（键盘中断/异常统一清理后重抛）
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest test/test_fspak_exporter.py -v`
Expected: 全 PASS

- [ ] **Step 5: 提交**

```bash
git add fspak/exporter.py
git commit -m "feat: fspak 通用打包器 write_pak——白名单校验+原子覆盖写"
```

---

### Task 3: project_store 条目收集函数

**Files:**
- Modify: `project_store.py`（文件末尾追加一节）
- Test: `test/test_pak_collect.py`

**Interfaces:**
- Consumes: `Project`/`ModelObj`/`CheckpointObj`/`GenGroup`（project_store 既有）、`export_track`（既有）
- Produces:
  - `collect_project_pak_entries(proj, include_barriers=True, include_generators=False, include_scene=True, project_root="project", barrier_root="barrier", scene_root="scene") -> list[tuple[str, str]]`
  - `collect_track_pak_entries(proj, track_id, include_barriers=True, include_scene=True, barrier_root="barrier", scene_root="scene", project_root="project") -> list[tuple[str, str]]`

- [ ] **Step 1: 写失败测试**

```python
"""test_pak_collect：外部导出条目收集（fspak-export spec 第 4 节）。
tmp 里搭假工程结构；全部 root 传绝对路径（不依赖 cwd）。"""
import json

import pytest

from project_store import (CheckpointObj, GenGroup, ModelObj, Project,
                           collect_project_pak_entries,
                           collect_track_pak_entries)


@pytest.fixture
def world(tmp_path):
    """假数据根：project/p1 + barrier(models/checkpoint/generators) + scene/s1"""
    (tmp_path / "project" / "p1").mkdir(parents=True)
    (tmp_path / "project" / "p1" / "project.json").write_text("{}", encoding="utf-8")
    (tmp_path / "project" / "p1" / "tex.png").write_bytes(b"\x89PNG")
    m = tmp_path / "barrier" / "models" / "cube"
    m.mkdir(parents=True)
    (m / "config.json").write_text(
        json.dumps({"name": "立方", "model": "cube.obj", "holder": {}}),
        encoding="utf-8")
    (m / "cube.obj").write_text("v 0 0 0")
    cp = tmp_path / "barrier" / "checkpoint"
    cp.mkdir(parents=True)
    (cp / "cp1.json").write_text(
        json.dumps({"name": "门", "shape": [0, 0, 2, 0, 1, 2]}),
        encoding="utf-8")
    g = tmp_path / "barrier" / "generators" / "g1"
    g.mkdir(parents=True)
    (g / "gen.py").write_text("# 生成器", encoding="utf-8")
    s = tmp_path / "scene" / "s1"
    s.mkdir(parents=True)
    (s / "config.json").write_text(
        json.dumps({"name": "场景", "model": "m.obj"}), encoding="utf-8")
    return tmp_path


def _proj():
    return Project(pid="p1", name="测试", scene="s1",
                   models=[ModelObj(type="cube")],
                   checkpoints=[CheckpointObj(type="cp1")],
                   generators=[GenGroup(gid="g1", id="g1")])


def _arcs(entries):
    return sorted(a for _s, a in entries)


def test_project_collect_full(world):
    e = collect_project_pak_entries(
        _proj(), include_barriers=True, include_generators=True,
        include_scene=True, project_root=str(world / "project"),
        barrier_root=str(world / "barrier"), scene_root=str(world / "scene"))
    assert _arcs(e) == [
        "barrier/checkpoint/cp1.json",
        "barrier/generators/g1/gen.py",
        "barrier/models/cube/config.json",
        "barrier/models/cube/cube.obj",
        "project/p1/project.json",
        "project/p1/tex.png",
        "scene/s1/config.json",
    ]


def test_project_collect_defaults_no_generators(world):
    # 默认：物件/场景开、生成器关
    e = collect_project_pak_entries(
        _proj(), project_root=str(world / "project"),
        barrier_root=str(world / "barrier"), scene_root=str(world / "scene"))
    arcs = _arcs(e)
    assert "barrier/generators/g1/gen.py" not in arcs
    assert "barrier/models/cube/cube.obj" in arcs
    assert "scene/s1/config.json" in arcs


def test_project_collect_missing_reference_raises(world):
    proj = _proj()
    proj.models.append(ModelObj(type="ghost"))    # 本地无此模型
    with pytest.raises(FileNotFoundError):
        collect_project_pak_entries(
            proj, project_root=str(world / "project"),
            barrier_root=str(world / "barrier"), scene_root=str(world / "scene"))


def test_track_collect(world):
    e = collect_track_pak_entries(
        _proj(), "t1", barrier_root=str(world / "barrier"),
        scene_root=str(world / "scene"), project_root=str(world / "project"))
    arcs = _arcs(e)
    # 恒含 track/t1/config.json；默认物件+场景；无生成器
    assert "track/t1/config.json" in arcs
    assert "barrier/models/cube/cube.obj" in arcs
    assert "scene/s1/config.json" in arcs
    assert not any(a.startswith("barrier/generators") for a in arcs)
    # 收集走临时目录：调用方数据根不落任何 track 文件
    assert not (world / "track").exists()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest test/test_pak_collect.py -v`
Expected: FAIL（ImportError: cannot import name 'collect_project_pak_entries'）

- [ ] **Step 3: 写实现**（project_store.py 末尾追加）

```python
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


def collect_track_pak_entries(proj, track_id, include_barriers=True,
                              include_scene=True, barrier_root="barrier",
                              scene_root="scene",
                              project_root="project") -> list:
    """赛道包条目：临时目录跑 export_track（复用剥离/贴图/自校验）→
    track/<track_id>/ +（可选）物件/场景。无生成器开关（赛道档剥离生成器，
    spec 第 5 节）。"""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        dest = export_track(proj, track_id, track_root=td,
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest test/test_pak_collect.py -v`
Expected: 全 PASS

- [ ] **Step 5: 提交**

```bash
git add project_store.py
git commit -m "feat: 工程包/赛道包条目收集——被引用物件/生成器/场景可选打包"
```

---

### Task 4: UI 接线（菜单/弹窗/系统保存窗/屏方法）

**Files:**
- Modify: `screens/editor_ui.py`（draw_menu_bar 两菜单项、draw_popups 两 kind、system_save_dialog + _zenity_save_dialog）
- Modify: `screens/track_editor.py`（import 区 + export_pak 方法，放 export 方法之后）

**Interfaces:**
- Consumes: `collect_project_pak_entries`/`collect_track_pak_entries`（Task 3）、`write_pak`（Task 2）、`auto_pid`（project_store 既有）
- Produces: `TrackEditorScreen.export_pak(path, mode, pack_objs, pack_gens, pack_scene) -> "str | None"`（错误字符串或成功 None）；`editor_ui.system_save_dialog(title, current="") -> "str | None"`

**测试说明**：本任务为薄 UI 接线（spec 第 7 节明确不单测弹窗与系统窗），验证 =
导入冒烟 + 既有回归；逻辑核心已在 Task 2/3 覆盖。

- [ ] **Step 1: 菜单项**（editor_ui.py draw_menu_bar，现有「另存为…」「导出为赛道…」菜单项之后各加一项）

```python
            if imgui.menu_item("另存为(外部)…")[0]:
                ed.close_gen_op()
                ed.dialog = ("export_pak", {"mode": "project"})
            if imgui.menu_item("导出为赛道(外部)…")[0]:
                ed.close_gen_op()
                ed.dialog = ("export_pak", {"mode": "track"})
```

（位置：前者紧跟现有「另存为…」分支后，后者紧跟现有「导出为赛道…」分支后，
均在 `imgui.separator()` 之前。）

- [ ] **Step 2: 系统保存窗**（editor_ui.py，紧随 system_open_dialog 之后）

```python
def _zenity_save_dialog(title, current=""):
    """zenity 保存窗（--save）。返回路径；取消/出错返回 None（不区分）。"""
    import shutil
    import subprocess
    if shutil.which("zenity") is None:
        return None
    cmd = ["zenity", "--file-selection", "--save", f"--title={title}",
           "--file-filter=扩展包 | *.fspak", "--file-filter=所有文件 | *"]
    if current:
        cmd.append(f"--filename={current}")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def system_save_dialog(title, current=""):
    """系统原生保存窗（spec 第 5 节）：zenity 优先（--save），tkinter
    asksaveasfilename 回退。阻塞模态；取消返回 None。Tk root 缓存复用。"""
    path = _zenity_save_dialog(title, current)
    if path is not None:
        return path
    import tkinter as tk
    from tkinter import filedialog
    if _TK["root"] is None:
        _TK["root"] = tk.Tk()
        _TK["root"].withdraw()
    root = _TK["root"]
    root.attributes("-topmost", True)
    try:
        path = filedialog.asksaveasfilename(
            parent=root, title=title, defaultextension=".fspak",
            filetypes=[("扩展包", "*.fspak"), ("所有文件", "*.*")])
    finally:
        root.attributes("-topmost", False)
    return str(path) if path else None
```

- [ ] **Step 3: 弹窗**（editor_ui.py draw_popups，`elif kind == "quit_confirm"` 之前插入两个新分支）

```python
    elif kind == "export_pak":
        title = ("另存为工程(外部)" if payload.get("mode") == "project"
                 else "导出为赛道(外部)")
        imgui.open_popup(title)
        if imgui.begin_popup_modal(title,
                                   flags=imgui.WINDOW_ALWAYS_AUTO_RESIZE)[0]:
            # 参数一：文件名（完整路径）+ 浏览（系统保存窗，spec 第 5 节）
            changed, nv = imgui.input_text(
                "文件名", payload.setdefault("path", ""), 300)
            if changed:
                payload["path"] = nv
            imgui.same_line()
            if imgui.button("浏览…", u(80), u(0)):
                picked = system_save_dialog(title, payload.get("path", ""))
                if picked:
                    payload["path"] = picked
            # 参数二：打包物件（+ 子项打包生成器，仅工程模式渲染）
            _, payload["objs"] = imgui.checkbox(
                "打包物件", payload.get("objs", True))
            if payload.get("mode") == "project":
                imgui.indent()
                if payload["objs"]:
                    _, payload["gens"] = imgui.checkbox(
                        "打包生成器", payload.get("gens", False))
                else:
                    # 父项关闭：置灰只读（不可交互满足「父开才可开」）
                    imgui.push_style_color(imgui.COLOR_TEXT, 1, 1, 1, 0.4)
                    imgui.text("打包生成器（需先开启打包物件）")
                    imgui.pop_style_color(1)
                imgui.unindent()
            # 参数三：打包场景
            _, payload["scene"] = imgui.checkbox(
                "打包场景", payload.get("scene", True))
            if not payload["scene"]:
                imgui.text("未打包场景：安装方需本机已有该场景")
            if not payload["objs"]:
                imgui.text("未打包物件：安装方需本机已有对应物件定义")
            if imgui.button("导出", u(100), u(30)):
                path = payload.get("path", "").strip()
                if not path:
                    payload["error"] = "请填写导出路径"
                else:
                    if not path.lower().endswith(".fspak"):
                        path += ".fspak"     # 自动补后缀（spec 第 5 节）
                    err = ed.export_pak(
                        path, payload.get("mode", "project"),
                        payload.get("objs", True), payload.get("gens", False),
                        payload.get("scene", True))
                    if err:
                        payload["error"] = err
                    # 成功：export_pak 已把 dialog 换成 info 弹窗
            imgui.same_line()
            if imgui.button("取消", u(100), u(30)):
                ed.dialog = None
            if "error" in payload:
                imgui.text(payload["error"])
            imgui.end_popup()
    elif kind == "info":
        imgui.open_popup("提示")
        if imgui.begin_popup_modal("提示",
                                   flags=imgui.WINDOW_ALWAYS_AUTO_RESIZE)[0]:
            imgui.text(payload.get("msg", ""))
            if imgui.button("知道了", u(100), u(30)):
                ed.dialog = None
            imgui.end_popup()
```

- [ ] **Step 4: 屏方法**（track_editor.py）

import 区（第 28 行附近的 project_store import 列表）追加
`collect_project_pak_entries, collect_track_pak_entries`；新增一行
`from fspak.exporter import write_pak`。

`export` 方法之后追加：

```python
    def export_pak(self, path, mode, pack_objs, pack_gens, pack_scene):
        """外部导出 .fspak（spec 2026-12-04-fspak-export 第 5 节）。
        成功置 info 弹窗并返回 None；失败返回错误字符串（弹窗行内显示，
        用户的路径/开关输入不丢失）。"""
        try:
            if mode == "project":
                entries = collect_project_pak_entries(
                    self.proj, include_barriers=pack_objs,
                    include_generators=pack_gens, include_scene=pack_scene)
            else:
                # 赛道 id 与「导出为赛道…」同法：名称派生（自动过白名单）
                track_id = auto_pid(self.proj.name)
                entries = collect_track_pak_entries(
                    self.proj, track_id, include_barriers=pack_objs,
                    include_scene=pack_scene)
            write_pak(path, entries)
        except Exception as e:
            log.warning("外部导出失败: %s", e, exc_info=True)
            return str(e)
        log.info("exported fspak: %s (mode=%s objs=%s gens=%s scene=%s)",
                 path, mode, pack_objs, pack_gens, pack_scene)
        self.dialog = ("info", {"msg": f"已导出到 {path}"})
        return None
```

（`auto_pid` 已在 track_editor.py 的 project_store import 列表内——先确认，
缺则补。）

- [ ] **Step 5: 验证**

```bash
python -c "from screens import editor_ui, track_editor; print('IMPORT_OK')"
python -m pytest test/ -k "editor or track" -v
```
Expected: IMPORT_OK；editor/track 相关既有测试全 PASS（无新增失败）。

- [ ] **Step 6: 提交**

```bash
git add screens/editor_ui.py screens/track_editor.py
git commit -m "feat: 编辑器外部导出菜单/弹窗/系统保存窗——工程与赛道 fspak"
```

---

### Task 5: 冒烟 + 全量回归

**Files:** 无新改动（验证任务）

**Interfaces:**
- Consumes: 全部前序产物

- [ ] **Step 1: 端到端冒烟（无 GUI，控制器级）**

```bash
cd /home/oren/project/codes/python/FlamingSkyFPV
python - <<'PY'
# 端到端：假工程 → 收集 → write_pak → inspect_pak 合法（stdin 模式须先补仓库根）
import sys, tempfile, os
sys.path.insert(0, "/home/oren/project/codes/python/FlamingSkyFPV")
from pathlib import Path
from project_store import (CheckpointObj, ModelObj, Project,
                           collect_project_pak_entries)
from fspak.exporter import write_pak
from fspak.inspect import inspect_pak

td = Path(tempfile.mkdtemp())
for rel, data in {
    "project/p1/project.json": b"{}",
    "barrier/models/cube/config.json": b'{"name":"c","model":"c.obj"}',
    "barrier/models/cube/c.obj": b"v 0 0 0",
    "barrier/checkpoint/cp1.json": b'{"name":"g","shape":[0,0,2,0,1,2]}',
    "scene/s1/config.json": b'{"name":"S","model":"m.obj"}',
}.items():
    p = td / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
proj = Project(pid="p1", name="冒烟", scene="s1",
               models=[ModelObj(type="cube")],
               checkpoints=[CheckpointObj(type="cp1")])
entries = collect_project_pak_entries(
    proj, project_root=str(td / "project"), barrier_root=str(td / "barrier"),
    scene_root=str(td / "scene"))
out = td / "smoke.fspak"
write_pak(str(out), entries)
plan = inspect_pak(str(out), data_root=str(td))
assert plan.valid and "project/p1/project.json" in plan.entries, plan.error
print("SMOKE_OK", len(plan.entries), "entries")
PY
```
Expected: `SMOKE_OK N entries`

- [ ] **Step 2: 全量回归**

Run: `python -m pytest test/ -v`
Expected: 对照台账基线（2026-12-04：951P/4F——vendored soup3D 2 + landing 1 + seam 1
为已知历史失败）；本次新增 test_fspak_exporter/test_pak_collect/inspect 增例全绿，
失败集合不扩大。

- [ ] **Step 3: 提交（如冒烟/回归暴露问题，修复后按所属任务风格提交；全绿则无本任务提交）**

---

## Self-Review 记录

- **Spec 覆盖**：§2→Task 1；§3→Task 2；§4→Task 3；§5（菜单/弹窗/保存窗/屏方法/info 弹窗/自动后缀/覆盖/行内错误）→Task 4；§6 依赖方向→各任务约束；§7 测试→Task 1/2/3 + Task 5 冒烟回归。无缺口。
- **占位符**：无 TBD/弱断言占位。
- **类型一致性**：`write_pak(dest_path, entries)`（T2/T4/T5 一致）；两收集函数签名（T3/T4/T5 一致）；`export_pak(path, mode, pack_objs, pack_gens, pack_scene) -> "str | None"`（T4 弹窗调用一致）。
