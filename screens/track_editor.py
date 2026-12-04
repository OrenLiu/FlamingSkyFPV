"""赛道编辑器 Screen（3.2 期，spec docs/specs/2026-11-30-track-editor-design.md）。

职责：场景加载（无物理）、编辑器自由相机、3D 交互事件路由、覆盖层渲染
（检查点轮廓/序号/箭头、选中 OBB、起飞标记、手柄、参考图）、undo 接线。
UI 面板绘制在 screens/editor_ui.py（状态在本类上）。"""
import copy
import itertools
import logging
import math
import shutil
import tempfile
from pathlib import Path

import glm
import imgui
import pygame
import soup3D
from ui_scale import u

from editor.commands import UndoStack, project_state
from editor.generators import (GeneratorError, default_params,
                               list_generators, run_generator)
from editor.picking import (axis_drag_s, axis_screen_hit, cam_quat,
                            checkpoint_segments, circle_points, obb_corners,
                            obb_segments, orient_axes, parse_obj_triangles,
                            polyline_screen_hit, quantize, ray_obb,
                            ray_triangles, screen_angle, screen_rect_overlap,
                            screen_to_ray, takeoff_segments)
from project_store import (CheckpointObj, GenGroup, ModelObj, Project,
                           ReferenceObj, auto_pid, collect_project_pak_entries,
                           collect_track_pak_entries, copy_project,
                           export_track, import_asset, save_project)
from fspak.exporter import write_pak
from race import project_marker
from scene_loader import list_scenes
from static_render import render_static
from track_loader import (apply_texture_replacement, load_barrier_model,
                          load_checkpoint_def)
from .base import Screen
from .editor_render import LinePainter, QuadPainter

log = logging.getLogger(__name__)

TAKEOFF_UID = -1        # 起飞位姿的保留选择标识
CTRL_MOVE_STEP = 0.5    # 精准模式步进（spec §4.3）
GIZMO_SCREEN_PX = 90.0  # 手柄轴的屏幕长度基准（像素）
HANDLE_PX = 14.0        # 创建手柄标记的屏幕半径基准（像素）
HANDLE_COL = (0.35, 0.95, 0.5, 1.0)   # 创建手柄标记色（绿，区别于选中黄）


def _qmul_tuple(qd: glm.quat, q0: tuple) -> tuple:
    """世界侧左乘四元数（旋转绕世界轴），返回 (w,x,y,z) 元组"""
    r = qd * glm.quat(*q0)
    return (r.w, r.x, r.y, r.z)


def snap3(o) -> tuple:
    """变换三槽快照 (pos, 朝向, size)：参考图无 toward，第二槽存 yaw 度数
    （与 _gizmo_pick 的 snap0 同约定）；commit_obj_transform 的 before 同构"""
    return (tuple(o.pos),
            float(o.yaw) if isinstance(o, ReferenceObj) else tuple(o.toward),
            tuple(o.size))


def _restore3(o, t) -> None:
    """就地恢复 snap3 快照（参考图朝向落 yaw 字段，不造实例属性）"""
    if isinstance(o, ReferenceObj):
        o.pos, o.yaw, o.size = t[0], t[1], t[2]
    else:
        o.pos, o.toward, o.size = t


def _apply_gmeta(objs, origin, toward, scale) -> None:
    """把组变换施加到新生成的物件列表（origin=组锚点，即生成器脚本
    局部系原点 (0,0,0) 的世界位置，直接取自 GenGroup.pos）：
    world = origin + q·(local·scale)，toward 随组旋转、size 等比缩放。
    锚点是脚本原点而非重算的质心——调参增删构件（如方形单门勾选
    左右件）时生成帧不动，不引发整组平移。"""
    q = glm.quat(*toward)
    o0 = glm.vec3(*origin)
    for o in objs:
        o.toward = _qmul_tuple(q, tuple(o.toward))
        p = o0 + q * (glm.vec3(*o.pos) * scale)
        o.pos = (p.x, p.y, p.z)
        o.size = tuple(v * scale for v in o.size)


class TrackEditorScreen(Screen):
    def __init__(self, proj: Project):
        self.proj = proj
        self.undo = UndoStack()
        self.selection = set()            # uid 集合（含 TAKEOFF_UID）
        self.gizmo = "move"               # move / rotate / scale
        self.gizmo_space = "global"       # global=世界轴 / local=物体朝向轴
        self.cp_display = "index"         # index / arrow
        self.place = None                 # ("model", type) | ("checkpoint", type) | ("gen", id)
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
        self._obj_tex = {}                # uid -> 开档时 texture 深拷贝（重开判据）
        self.barrier_defs = {}            # type -> BarrierModelDef
        self._bbox = {}                   # type -> (center, half) 局部包围盒
        self.cp_defs = {}                 # type -> CheckpointDef
        self.asset_gens = []              # [GeneratorDef]
        self.invalid_barrier_names = []   # 解析失败的 barrier（物件栏禁用显示）
        self.invalid_cp_names = []        # 解析失败的检查点（同上）
        self.invalid_gen_ids = []         # 解析失败的生成器（同上）
        self.dialog = None                # ("kind", payload) 弹窗状态
        self.filedlg = None               # FileDialog 常驻实例
        self.gen_op = None                # 生成器实时调参会话（Blender 式浮窗）
        self._dialog_prev = None          # 上一帧 dialog（弹窗会话切换基准）
        self.box_drag_rect = None         # 框选矩形（UI 画）
        self.panel_before = {}            # 数值编辑会话快照 {key: before}
        # 交互状态
        self._drag = None                 # ("cam"/"pan"/"box"/"gizmo", payload)
        self._clipboard = None            # (objs, anchor_pos, {gid: GenGroup})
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
        # 天空盒（flight._load_scene 同款）：编辑器此前无 _model 属性，
        # SceneDrawer.faces 恒空 → 画质包 has_scene=False，天空/阴影/粗糙度
        # 通道全程不生效；scene_faces 接通后一并补齐背景
        renderer = getattr(self.app, "_frame_renderer", None)
        if renderer is not None and hasattr(renderer, "set_sky"):
            renderer.set_sky(sc.sky["sun_yaw"], sc.sky["sun_pitch"],
                             sc.sky["sun_color"], sc.sky["panorama"] or None)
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
        self._obj_tex = {}
        if self._lines is not None:
            self._lines.dispose()
            self._lines = None
        for q in self._quads.values():
            q.dispose()
        self._quads = {}

    def reload(self):
        """窗口重建后：GL 资源全量重载。审查修复：仅重建线/quad 不够——
        旧 GL 上下文销毁后 _obj_models 的 rend_cached VAO/VBO 缓存与表面
        程序句柄全部失效，场景模型同理，必须整体重走 enter 加载链。
        副作用：相机回到初始位姿（takeoff 上方俯视，可接受）。"""
        if self._sun is not None:        # 先销毁，防 enter 二次建灯叠加
            self._sun.destroy()
            self._sun = None
        if self._lines is not None:      # 置 None：enter 提前 return 时留旧引用
            self._lines.dispose()
            self._lines = None
        for q in self._quads.values():
            q.dispose()
        self._quads = {}
        self._obj_models.clear()
        self._obj_tex.clear()
        self._scene_model = None
        self.invalid_barrier_names.clear()   # enter 的 _load_assets 会重收集
        self.invalid_cp_names.clear()
        self.invalid_gen_ids.clear()
        self.enter(self.app)

    # ---- 对象渲染实例 ----
    def rebuild_render_models(self):
        """同步 proj.models → _obj_models（新增开模型、删除弃引用），并对
        每个仍存在的模型全量重放变换（goto/turn_quat/size，幂等廉价）——
        undo/redo 的 apply_state 用快照深拷贝重绑 proj.models（新实例、同
        uid），只按 uid 跳过会让网格停在拖后位姿（终审 I-1）；粘贴等一切
        重绑路径同覆盖。材质在开模型时烘焙：texture 与开档快照（_obj_tex）
        不同则弃实例重开，撤销材质编辑后视口才回退（终审 I-2 配套）。"""
        for m in self.proj.models:
            cached = self._obj_tex.get(m.uid)
            if m.uid in self._obj_models and cached is not None \
                    and m.texture != cached:
                self._obj_models.pop(m.uid)   # 材质已变：弃实例走重开分支
            if m.uid not in self._obj_models:
                bd = self.barrier_defs.get(m.type)
                if bd is None:
                    continue             # 资产缺失：占位线框（渲染层处理）
                # 材质替换（flight._load_track 同款三步链）：open_mtl 出纯
                # Data → holder 匹配替换（颜色原样、贴图按工程目录解析）→
                # Data 传 open_obj；不替换时 mtl_data 为 None，open_obj 自
                # 己按路径读 .mtl（与旧行为一致）
                mtl_path = (bd.dir / bd.model).with_suffix(".mtl")
                mtl_data = None
                if mtl_path.exists():
                    mtl_data = soup3D.open_mtl(str(mtl_path), data_only=True)
                    if m.texture:
                        apply_texture_replacement(
                            mtl_data, bd.holder, m.texture,
                            Path("project") / self.proj.pid)
                model = soup3D.open_obj(str(bd.dir / bd.model), mtl_data,
                                        surface=self.app.preset.surface_class)
                self._obj_models[m.uid] = model
                self._obj_tex[m.uid] = copy.deepcopy(m.texture)
            self.apply_transform(m)      # 既有实例也重放：重绑后位姿同步
        for uid in list(self._obj_models):
            if not any(m.uid == uid for m in self.proj.models):
                del self._obj_models[uid]
                self._obj_tex.pop(uid, None)

    def apply_transform(self, m):
        """把 ModelObj 的 pos/toward/size 应用到渲染实例（变更时调用）"""
        model = self._obj_models.get(m.uid)
        if model is not None:
            model.goto(*m.pos)
            model.turn_quat(tuple(m.toward))
            model.size(*m.size)

    def rebuild_textures(self, o):
        """材质变更后重开该物件渲染实例（材质替换发生在 open_obj 层）"""
        self._obj_models.pop(o.uid, None)
        self.rebuild_render_models()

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
        # 窗口化用 imgui io.display_size（App 由 VIDEORESIZE 事件维护的权威
        # 值）：pygame surface 尺寸不随真实拖拽更新（app.py 已知坑），用它的
        # 话 resize 后投影/标注会按旧窗口尺寸换算 → 序号/箭头偏移
        io = imgui.get_io()
        return (0.0, 0.0, io.display_size.x, io.display_size.y)

    def project_point(self, point):
        """世界点 → 屏幕（None=机后/视锥外）；供 UI 层共用"""
        return project_marker(point, tuple(self.cam_pos), self.cam_quat_now(),
                              soup3D.proj_fov, self.view_rect())

    # ---- 拾取 ----
    def _ray(self, px, py):
        return screen_to_ray(px, py, tuple(self.cam_pos), self.cam_quat_now(),
                             soup3D.proj_fov, self.view_rect())

    def _obj_obb(self, o):
        """物件的 OBB (center, half, quat)。模型用包围盒×size；检查点/参考图
        用薄板。资产缺失的模型用 0.5m 小立方兜底。
        审查修复：按类型 isinstance 分派（dataclass 值相等会让 `in` 误判，
        且 ReferenceObj 无 toward 字段——无条件 glm.quat(*o.toward) 必炸）。"""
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
        else:                            # 参考图（贴地面，无 toward）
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
        # 框选拖拽中：每帧刷新矩形供 UI 背景层绘制（_finish_box 收尾清 None）
        if self._drag is not None and self._drag[0] == "box":
            x0, y0 = self._drag[1]
            self.box_drag_rect = (x0, y0, *pygame.mouse.get_pos())

    def render_ui(self):
        # 惰性导入防环：editor_ui 顶层 import 本模块的常量与 snap3
        from screens.editor_ui import draw_ui
        draw_ui(self)

    def render_scene(self):
        if self._scene_model is None:
            return
        models = [self._scene_model] + [self._obj_models[m.uid]
                                        for m in self.proj.models
                                        if m.uid in self._obj_models]
        render_static(models)
        self._render_overlays()

    def scene_faces(self):
        """画质包 (model, face) 反射视图（SceneDrawer.faces 优先采用）：
        场景模型 + 物件实例——编辑器此前无 _model 属性，faces 恒空导致
        阴影/粗糙度通道全程空转（编辑器视口无阴影的根因）。物件保持逐
        实例 Model（交互变换 goto/turn/size 需独立矩阵，与飞行侧烘焙
        合并不同）。"""
        if self._scene_model is None:
            return []
        out = [(self._scene_model, f) for f in self._scene_model.faces]
        for model in self._obj_models.values():
            out += [(model, f) for f in model.faces]
        return out

    def _render_overlays(self):
        """覆盖层：参考图 → 检查点轮廓 → 选中 OBB → 起飞标记 → 手柄。
        view/proj 与 race.project_marker 同式自算。"""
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
        # 4.5) 创建手柄标记（选中组携带的再生成入口）：面向相机的绿色
        # 菱形、恒定屏幕像素、关深度测试不被遮挡；悬停提亮
        hov = self._handle_hover()
        h_norm, h_hot = [], []
        for i, (carrier, h, g) in enumerate(self._selected_handles()):
            p = self._handle_marker_world(g, h)
            if glm.distance(self.cam_pos, p) < 1e-6:
                continue                     # 相机恰在锚点：法向不可求
            xy = project_marker((p.x, p.y, p.z), tuple(self.cam_pos), q,
                                soup3D.proj_fov, self.view_rect())
            if xy is None:
                continue
            # 菱形=绕视线轴的正交四边形（circle_points segs=4）
            axis = glm.normalize(self.cam_pos - p)
            pts = circle_points(p, axis, self._handle_radius(p), segs=4)
            hot = i == hov
            col = tuple(min(1.0, c * 0.45 + 0.62)
                        for c in HANDLE_COL[:3]) + (1.0,) if hot else HANDLE_COL
            tgt = h_hot if hot else h_norm
            for a_, b_ in zip(pts, pts[1:]):
                tgt += (a_.x, a_.y, a_.z, *col, b_.x, b_.y, b_.z, *col)
        if self._lines is not None:
            if h_norm:
                self._lines.draw(h_norm, view, proj, width=u(2), depth=False)
            if h_hot:
                self._lines.draw(h_hot, view, proj, width=u(3.5),
                                 depth=False)
        # 5) 变换手柄（Task 12 接线）
        self._gizmo_draw(view, proj)

    # ---- 选择 ----
    def _uid_obj(self, uid):
        """uid → 物件（或 takeoff 标记；返回 None 表示无）"""
        for o in (self.proj.models + self.proj.checkpoints
                  + self.proj.references):
            if o.uid == uid:
                return o
        return "takeoff" if uid == TAKEOFF_UID else None

    # ---- 生成器组（整组处理，用户裁定）----
    def _group(self, gid):
        """gid → GenGroup（无则 None）"""
        return next((g for g in self.proj.generators if g.gid == gid), None)

    def group_members(self, gid) -> list:
        """组成员（模型+检查点；参考图无 gid 恒不属组）"""
        return [o for o in self.proj.models + self.proj.checkpoints
                if o.gid == gid]

    def _group_uids(self, gid) -> set:
        return {o.uid for o in self.group_members(gid)}

    def _expand_uid(self, uid) -> set:
        """uid → 选择集合：生成器组成员展开为整组 uid（组是原子单位——
        点击/Ctrl 点选/框选命中任一成员＝命中整组）；其余（普通物件/
        参考图/起飞标记）原样单件；None → 空集"""
        if uid is None:
            return set()
        o = self._uid_obj(uid)
        gid = getattr(o, "gid", None) if isinstance(
            o, (ModelObj, CheckpointObj)) else None
        return self._group_uids(gid) if gid is not None else {uid}

    def group_centroid(self, gid) -> tuple:
        """组质心（成员 pos 均值；空组回原点）"""
        ms = self.group_members(gid)
        if not ms:
            return (0.0, 0.0, 0.0)
        acc = glm.vec3(0.0)
        for o in ms:
            acc += glm.vec3(*o.pos)
        c = acc / len(ms)
        return (c.x, c.y, c.z)

    def group_move(self, gid, delta) -> None:
        """整组平移（面板组级位置编辑用）；组锚点随平移同步"""
        d = glm.vec3(*delta)
        for o in self.group_members(gid):
            p = glm.vec3(*o.pos) + d
            o.pos = (p.x, p.y, p.z)
            self.apply_transform(o)
        g = self._group(gid)
        if g is not None:
            p = glm.vec3(*g.pos) + d
            g.pos = (p.x, p.y, p.z)

    def group_rotate(self, gid, q_rel) -> None:
        """整组绕组锚点（脚本原点世界位置）旋转 q_rel：成员 pos/toward
        同步，组朝向一并更新（组的共用局部坐标系随之转动）；锚点是刚体
        上的定点，旋转不改变其世界位置"""
        a = glm.vec3(*self._group(gid).pos) if self._group(gid) \
            else glm.vec3(*self.group_centroid(gid))
        for o in self.group_members(gid):
            o.toward = _qmul_tuple(q_rel, tuple(o.toward))
            p = a + q_rel * (glm.vec3(*o.pos) - a)
            o.pos = (p.x, p.y, p.z)
            self.apply_transform(o)
        g = self._group(gid)
        if g is not None:
            g.toward = _qmul_tuple(q_rel, tuple(g.toward))

    def group_scale(self, gid, f: float) -> None:
        """整组等比缩放：size 全分量 ×f、位置绕组锚点（脚本原点世界
        位置）缩放（单轴缩放对生成器组无效——组只能整体缩放）；组累计
        缩放因子同步，锚点位置不变"""
        g = self._group(gid)
        a = glm.vec3(*g.pos) if g is not None \
            else glm.vec3(*self.group_centroid(gid))
        for o in self.group_members(gid):
            o.size = tuple(max(0.05, v * f) for v in o.size)
            p = a + (glm.vec3(*o.pos) - a) * f
            o.pos = (p.x, p.y, p.z)
            self.apply_transform(o)
        if g is not None:
            g.scale = max(0.05, g.scale * f)

    def select_only(self, uid):
        self.selection = self._expand_uid(uid)

    def toggle_select(self, uid):
        """Ctrl 点选加减：组原子加减（命中成员＝整组加/整组减）"""
        if uid is None:
            return
        uids = self._expand_uid(uid)
        if self.selection & uids:
            self.selection -= uids
        else:
            self.selection |= uids

    def clear_selection(self):
        self.selection.clear()

    # ---- 创建手柄（生成器产物携带的再生成入口）----
    def _selected_handles(self) -> list:
        """选中集合内的创建手柄 [(载体物件, 手柄dict, 父组 GenGroup)]。
        组是原子选择单位（命中任一成员＝整组），故选中含手柄载体的组
        即显示该组全部手柄；手柄无组元数据不可换算，跳过。"""
        out = []
        for o in self.proj.models + self.proj.checkpoints:
            if o.uid in self.selection and getattr(o, "gid", None) \
                    is not None and o.handles:
                g = self._group(o.gid)
                if g is not None:
                    out += [(o, h, g) for h in o.handles]
        return out

    def _handle_world(self, g, h):
        """手柄局部数据 × 父组元数据 → 世界 (pos vec3, toward, scale)
        （与 _apply_gmeta 同式：world = g.pos + q·(h.pos·g.scale)——
        父组的旋转/缩放/平移自动传导到新生成器落点）"""
        q = glm.quat(*g.toward)
        p = glm.vec3(*g.pos) + q * (glm.vec3(*h["pos"]) * g.scale)
        return p, _qmul_tuple(q, tuple(h["toward"])), g.scale * h["scale"]

    def _handle_marker_world(self, g, h):
        """手柄标记（兼点击命中点）的世界位置：display 字段（同局部系）
        优先，缺省回落 pos（生成锚点）——显示位置与生成位置分离"""
        local = h.get("display", h["pos"])
        q = glm.quat(*g.toward)
        return glm.vec3(*g.pos) + q * (glm.vec3(*local) * g.scale)

    def _handle_radius(self, anchor) -> float:
        """手柄标记世界半径：恒定屏幕像素（HANDLE_PX）换算（同 _gizmo_len）"""
        dist = glm.distance(self.cam_pos, anchor)
        return dist * math.tan(math.radians(soup3D.proj_fov / 2)) \
            * (u(HANDLE_PX) / self.view_rect()[3]) * 2.0

    def _handle_hit(self, pos, tol: float):
        """手柄屏幕命中：手柄世界锚点投影距鼠标 < tol 的最近一条
        （锚点在机后/视锥外不参与）；返回 (载体, 手柄, 父组) 或 None"""
        best, best_d = None, tol
        for carrier, h, g in self._selected_handles():
            p = self._handle_marker_world(g, h)
            xy = project_marker((p.x, p.y, p.z), tuple(self.cam_pos),
                                self.cam_quat_now(), soup3D.proj_fov,
                                self.view_rect())
            if xy is None:
                continue
            d = math.hypot(pos[0] - xy[0], pos[1] - xy[1])
            if d < best_d:
                best, best_d = (carrier, h, g), d
        return best

    def _handle_hover(self) -> "int | None":
        """鼠标悬停的手柄序号（与点击同一判定 u(10)）：选中非空、非
        拖拽、鼠标不在 UI 上时才判定；用于绘制高亮"""
        if not self.selection or self._drag is not None:
            return None
        if imgui.get_io().want_capture_mouse:
            return None
        hit = self._handle_hit(pygame.mouse.get_pos(), u(10))
        if hit is None:
            return None
        hs = self._selected_handles()
        return hs.index(hit) if hit in hs else None

    def _handle_click(self, pos):
        """左键命中创建手柄：启动手柄调参会话（浮窗预填手柄参数，初始
        组变换=手柄世界换算）。命中返回 (载体, 手柄)，未命中 None。
        在 _on_left_down 中先于 gizmo 判定——小目标优先，防误触手柄轴。"""
        hit = self._handle_hit(pos, u(10))
        if hit is None:
            return None
        _, h, g = hit
        err = self.start_gen_op_handle(g.gid, h)
        if err is not None:
            self.dialog = ("error", {"msg": err})
        return hit[:2]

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

    def open_file_dialog(self, purpose="reference", payload=None):
        """打开**系统原生**文件选择窗（zenity 优先、tkinter 回退；用户
        裁定替代自绘选择器）。阻塞式模态——选定后同帧分派；取消无操作；
        系统对话框不可用（无 zenity 且缺 python3-tk 等）时回退自绘 imgui
        FileDialog。"""
        self.close_gen_op()              # 新操作：先收口生成器调参会话
        payload = dict(payload or {}, purpose=purpose)
        path = None
        system_ok = True
        try:
            from screens.editor_ui import system_open_dialog
            path = system_open_dialog("选择图片")
        except Exception:
            system_ok = False
            log.warning("系统文件对话框不可用，回退内置选择器",
                        exc_info=True)
        if not system_ok:
            self.dialog = ("file", payload)      # 回退自绘选择器
            return
        if path is None:
            return                               # 用户取消
        self._dispatch_file_pick(purpose, payload, path)

    def _dispatch_file_pick(self, purpose, payload, path):
        """文件选择确认后的统一分派（系统窗与自绘选择器共用）：
        reference→加参考图；texture→贴图替换（含撤销入栈）。"""
        if purpose == "reference":
            self.add_reference(path)
            return
        o = next((x for x in self.proj.models
                  if x.uid == payload.get("uid")), None)
        if o is None:
            return
        name = import_asset(path, self.proj.pid, "tex")
        # 换贴图撤销（终审 I-2）：赋值前拍工程快照，push 入栈
        before_state = project_state(self.proj)
        o.texture[payload["opt"]] = name
        self.rebuild_textures(o)
        self.undo.push("换贴图", before_state, project_state(self.proj))

    def add_reference(self, path) -> "str | None":
        """添加参考图（Task 15）：拷入工程目录、按图像纵横比定世界尺寸
        （宽 10m）、放在相机视线落点（无交点则原点上方 0.1m）。撤销单元。"""
        name = import_asset(path, self.proj.pid, "ref")
        self.close_gen_op()              # 新操作：先收口生成器调参会话
        try:
            import imageio.v2 as imageio
            w, h = imageio.imread(path).shape[:2][::-1]   # (高,宽)→(宽,高)
        except Exception:            # 非图片/读失败：退 1:1 方块（宽仍 10m）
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

    def remove_uid(self, uid):
        """删除单个 uid 的物件并弃渲染实例；撤销单元。
        参考图无 gid 字段——getattr 取值防 AttributeError（实现修正）。"""
        o = self._uid_obj(uid)
        if not isinstance(o, (ModelObj, CheckpointObj, ReferenceObj)):
            return
        gid = getattr(o, "gid", None)     # ReferenceObj 无 gid

        def _rm():
            for lst in (self.proj.models, self.proj.checkpoints,
                        self.proj.references):
                if o in lst:
                    lst.remove(o)
            if gid is not None and not any(
                    x.gid == gid for x in self.proj.models
                    + self.proj.checkpoints):
                self.proj.generators = [g for g in self.proj.generators
                                        if g.gid != gid]   # 组空则清参数
            self._obj_models.pop(uid, None)
            self._obj_tex.pop(uid, None)
            q = self._quads.pop(uid, None)
            if q:
                q.dispose()
            self.selection.discard(uid)
            self.rebuild_render_models()
        self.undo.commit(self.proj, "删除物件", _rm)

    def delete_selected(self):
        self.close_gen_op()              # 新操作：先收口生成器调参会话
        for uid in list(self.selection):
            self.remove_uid(uid)

    # ---- 生成器实时调参（Blender 式操作面板）----
    def start_gen_op(self, gen_id, anchor):
        """视口点击落点后启动生成器调参会话：默认参数先出一版（产物
        脚本原点 (0,0,0) 对齐落点），左下角浮窗（editor_ui.draw_gen_op_panel）
        随调随重生成；返回错误字符串（成功 None）。会话期间的改动不入
        撤销栈，结束时（close_gen_op）并成一个撤销单元。"""
        self.close_gen_op()              # 新操作：先收口进行中的会话
        gd = next((g for g in self.asset_gens if g.id == gen_id), None)
        if gd is None:
            return f"生成器不存在: {gen_id}"
        self.gen_op = {"gen": gd, "gid": None, "anchor": tuple(anchor),
                       "values": default_params(gd),
                       "before": project_state(self.proj), "err": None}
        err = self.regen_gen_op()
        if err is not None:
            self.gen_op = None           # 首次生成就失败：不留会话
        return err

    def _migrate_group_anchor(self, grp, gd) -> None:
        """旧档锚点迁移：GenGroup.pos 旧语义=成员质心，新语义=生成器
        脚本局部原点的世界位置。以组参数跑一次生成器：现摆位若已匹配
        新语义（world = pos + q·(local·scale)）则不动；否则按旧语义
        公式（world = pos + q·((local−c)·scale)，c=原始产物质心）把
        锚点校正为等价的脚本原点位置（与现摆位逐点一致）。编辑会话
        开启时触发一次，保存后即固化新语义。"""
        values = default_params(gd)
        values.update(grp.params)
        try:
            out = run_generator(gd, values)
            locals_ = out["models"] + out["checkpoint"]
        except GeneratorError:
            return                       # 生成器不可用：维持原锚点
        ms = self.group_members(grp.gid)
        if not locals_ or len(locals_) != len(ms):
            return                       # 成员对不上（手改/半删）：不动
        q = glm.quat(*grp.toward)
        a = glm.vec3(*grp.pos)
        s = grp.scale
        want = sorted(tuple(round(v, 4) for v in
                            a + q * (glm.vec3(*o.pos) * s)) for o in locals_)
        got = sorted(tuple(round(v, 4) for v in o.pos) for o in ms)
        if want == got:
            return                       # 已是新语义
        c = sum((glm.vec3(*o.pos) for o in locals_), glm.vec3(0.0)) \
            / len(locals_)
        a = a - q * (c * s)              # 旧语义锚点 → 等价脚本原点位置
        grp.pos = (a.x, a.y, a.z)

    def start_gen_op_edit(self, gid):
        """编辑既有组参数的调参会话（用户裁定：与新建同款左下角浮窗，
        不再走中间大弹窗）：以组当前参数预填、不立即重生成（产物已在），
        改参才重生成；重生成保留整组变换——会话启动时捕获组元数据
        gmeta=(pos, toward, scale)，pos=脚本原点锚点（旧档先迁移）。
        返回错误字符串（成功 None）。"""
        self.close_gen_op()              # 新操作：先收口进行中的会话
        grp = self._group(gid)
        if grp is None:
            return f"组不存在: {gid}"
        gd = next((g for g in self.asset_gens if g.id == grp.id), None)
        if gd is None:
            return f"生成器不存在: {grp.id}"
        self._migrate_group_anchor(grp, gd)
        values = default_params(gd)      # 默认参数垫底（存档缺 key 容错）
        values.update(grp.params)
        self.gen_op = {"gen": gd, "gid": gid, "anchor": None, "values": values,
                       "gmeta": (tuple(grp.pos), tuple(grp.toward),
                                 float(grp.scale)),
                       "before": project_state(self.proj), "err": None}
        return None

    def start_gen_op_handle(self, parent_gid, handle):
        """点击创建手柄启动调参会话（同款左下角浮窗）：参数=手柄记录值
        垫底默认值；新生成器组的初始变换=手柄局部数据经父组元数据烘焙
        （父组的旋转/缩放/平移自动传导）。会话内重生成保留该初始变换，
        close_gen_op 收口一个撤销单元。返回错误字符串（成功 None）。"""
        self.close_gen_op()              # 新操作：先收口进行中的会话
        gd = next((g for g in self.asset_gens if g.id == handle["gen"]), None)
        if gd is None:
            return f"手柄引用的生成器不存在: {handle['gen']}"
        pg = self._group(parent_gid)
        if pg is None:
            return f"父组不存在: {parent_gid}"
        p, toward, scale = self._handle_world(pg, handle)
        values = default_params(gd)      # 默认参数垫底（手柄缺 key 容错）
        values.update(handle.get("params", {}))
        self.gen_op = {"gen": gd, "gid": None, "anchor": None,
                       "values": values,
                       "gmeta": ((p.x, p.y, p.z), toward, scale),
                       "handle": True,
                       "before": project_state(self.proj), "err": None}
        err = self.regen_gen_op()
        if err is not None:
            self.gen_op = None           # 首次生成就失败：不留会话
        return err

    def regen_gen_op(self):
        """调参会话重生成：整组替换旧成员（不动撤销栈——整段会话归
        close_gen_op 收口）。失败保留上一版产物并记 op["err"]（浮窗内
        提示），返回错误字符串（成功 None）。产物以脚本原点 (0,0,0)
        对齐组锚点（编辑会话=GenGroup.pos，保留整组缩放/旋转/位置；
        新建会话=视口落点），不重算质心——调参增删构件生成帧不动。"""
        op = self.gen_op
        if op is None:
            return None
        try:
            out = run_generator(op["gen"], op["values"])
        except GeneratorError as e:
            op["err"] = str(e)
            return str(e)
        models, cps = out["models"], out["checkpoint"]
        if not models and not cps:
            op["err"] = "生成器未产出任何物件"
            return op["err"]
        op["err"] = None
        objs = models + cps
        gid = op["gid"] or f"g{next(self._uid_seq)}"
        op["gid"] = gid
        gmeta = op.get("gmeta")
        if gmeta is not None:
            # 编辑会话：整组变换保留（锚点=脚本原点世界位置，gmeta 捕获）
            _apply_gmeta(objs, *gmeta)
        else:
            # 新建：脚本原点 (0,0,0) 直接对齐落点（会话内落点不变）
            ax, ay, az = op["anchor"]
            for o in objs:
                o.pos = (o.pos[0] + ax, o.pos[1] + ay, o.pos[2] + az)
        for o in objs:
            o.uid = next(self._uid_seq)
            o.gid = gid
        # 创建手柄挂载：carrier=本输出物件列表（models+checkpoint 合并序）
        # 中的序号，默认 0；越界/非法丢弃并告警。局部数据原样留在脚本
        # 局部系——世界换算延迟到显示/点击时（组变换自动传导）
        for h in out.get("handles", []):
            i = h.pop("carrier", 0)
            if isinstance(i, int) and 0 <= i < len(objs):
                objs[i].handles.append(h)
            else:
                log.warning("editor: 创建手柄 carrier 越界，丢弃: %r", h)
        # 整组替换 + 登记/更新参数组（中途保存也一致）
        self.proj.models = [m for m in self.proj.models if m.gid != gid] \
            + models
        self.proj.checkpoints = [c for c in self.proj.checkpoints
                                 if c.gid != gid] + cps
        grp = next((g for g in self.proj.generators if g.gid == gid), None)
        if grp is not None:
            grp.id = op["gen"].id
            grp.params = dict(op["values"])
            # toward/scale 不动（编辑会话保留变换；新建会话恒默认值）
        else:
            gg = GenGroup(gid=gid, id=op["gen"].id, params=dict(op["values"]))
            if gmeta is not None:
                # 手柄新建会话：初始组变换=手柄世界换算（落点会话 gmeta
                # 恒 None 走 anchor 分支；编辑会话组已存在不至此）
                gg.pos, gg.toward, gg.scale = gmeta
            self.proj.generators.append(gg)
        g = self._group(gid)
        if g is not None and gmeta is None:
            g.pos = tuple(op["anchor"])   # 新建组：锚点=脚本原点落点位置
        self.rebuild_render_models()
        self.selection = {o.uid for o in objs}
        return None

    def close_gen_op(self):
        """结束调参会话：整段（含所有重生成）入一个撤销单元。任何新的
        编辑操作前调用（幂等——未开会话时无操作）。"""
        op = self.gen_op
        if op is None:
            return
        self.gen_op = None
        self.undo.push("生成器生成", op["before"], project_state(self.proj))

    def reorder_checkpoint(self, i, j):
        """检查点调序（撤销单元）；调序后 checkpoint 顺序=穿越顺序"""
        self.close_gen_op()              # 新操作：先收口生成器调参会话
        cps = self.proj.checkpoints

        def _swap():
            cps[i], cps[j] = cps[j], cps[i]
        self.undo.commit(self.proj, "调序", _swap)

    # ---- 剪贴板 ----
    def copy_selected(self):
        self.close_gen_op()              # 新操作：先收口生成器调参会话
        objs = [o for o in self.proj.models + self.proj.checkpoints
                if o.uid in self.selection]
        if not objs:
            return
        # 连带组定义快照（粘贴保留为一组，用户裁定）：{旧 gid: GenGroup 深拷贝}
        groups = {}
        for o in objs:
            gid = getattr(o, "gid", None)
            if gid is not None and gid not in groups:
                g = self._group(gid)
                if g is not None:
                    groups[gid] = copy.deepcopy(g)
        self._clipboard = (copy.deepcopy(objs), self._selection_center(),
                           groups)
        self._paste_count = 0

    def paste(self, ground):
        """粘贴：ground=鼠标地面交点（保持复制锚点相对偏移），None 则
        原位 +X 偏移 1m/份。生成器组粘贴后仍为一组：分配新 gid、登记同
        id/参数/朝向的新 GenGroup（用户裁定，覆盖 spec §4.4 剥离 gid）"""
        if not self._clipboard:
            return
        self.close_gen_op()              # 新操作：先收口生成器调参会话
        objs, anchor, groups = self._clipboard
        self._paste_count += 1
        base = glm.vec3(*ground) if ground else (
            glm.vec3(*anchor) + glm.vec3(self._paste_count, 0, 0))
        new_objs = []

        def _mk():
            gid_map = {}                 # 旧 gid → 粘贴组新 gid
            for o in objs:
                n = copy.deepcopy(o)
                n.uid = next(self._uid_seq)
                og = getattr(o, "gid", None)
                if og is not None and og in groups:
                    if og not in gid_map:
                        gid_map[og] = f"g{next(self._uid_seq)}"
                        gc = copy.deepcopy(groups[og])
                        gc.gid = gid_map[og]
                        # 组锚点（脚本原点位置）随粘贴平移
                        gp = glm.vec3(*gc.pos) - glm.vec3(*anchor) + base
                        gc.pos = (gp.x, gp.y, gp.z)
                        self.proj.generators.append(gc)
                    n.gid = gid_map[og]
                else:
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

    # ---- 数值编辑撤销（UI 面板提交）----
    def commit_obj_transform(self, o, before):
        """数值输入改变换的撤销入栈：临时还原 before 拍快照，再还原现状。
        before 为面板编辑前的 snap3 三槽（参考图 yaw 槽约定见 snap3——
        简报裸 tuple(o.toward) 对参考图会 AttributeError，实现修正）"""
        after = snap3(o)
        _restore3(o, before)
        state_before = project_state(self.proj)
        _restore3(o, after)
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

    def commit_texture(self, o, before):
        """材质编辑的撤销入栈（终审 I-2，同 commit_obj_transform 快照法）：
        临时还原 before 拍工程快照、再还原现状后 push。before 为编辑前的
        texture 深拷贝（dict）；视觉重开由调用侧 rebuild_textures 负责"""
        after = o.texture
        o.texture = before
        state_before = project_state(self.proj)
        o.texture = after
        self.undo.push("改材质", state_before, project_state(self.proj))

    def commit_ref_style(self, r, before):
        """参考图透明度滑条失焦的撤销入栈（同上快照法）；before 为编辑前
        的 (opacity, top) 二元组（覆盖按钮走 undo.commit，不经此）"""
        after = (r.opacity, r.top)
        r.opacity, r.top = before
        state_before = project_state(self.proj)
        r.opacity, r.top = after
        self.undo.push("改参考图透明度", state_before, project_state(self.proj))

    def commit_group_edit(self, key):
        """组级面板编辑（位置/姿态/整体缩放）失焦的撤销入栈：panel_before
        里存的是编辑前的工程快照（组面板 _grp_before / 单件组员 _begin
        登记，覆盖组元数据）；相等（无实际变化）push 自行丢弃"""
        state = self.panel_before.pop(key, None)
        if state is not None:
            self.undo.push("改组参数", state, project_state(self.proj))

    # ---- 保存/导出/退出（Task 16）----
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

    def export_pak(self, path, mode, pack_objs, pack_gens, pack_scene):
        """外部导出 .fspak（spec 2026-12-04-fspak-export 第 5 节）。
        成功置 info 弹窗并返回 None；失败返回错误字符串（弹窗行内显示，
        用户的路径/开关输入不丢失）。"""
        staging = None
        try:
            if mode == "project":
                entries = collect_project_pak_entries(
                    self.proj, include_barriers=pack_objs,
                    include_generators=pack_gens, include_scene=pack_scene)
            else:
                # 赛道 id 与「导出为赛道…」同法：名称派生（自动过白名单）。
                # staging 持有到 write_pak 消费后（真值回归 2026-12-04），
                # finally 统一清理
                staging = tempfile.mkdtemp(prefix="fspak_track_")
                track_id = auto_pid(self.proj.name)
                entries = collect_track_pak_entries(
                    self.proj, track_id, staging_dir=staging,
                    include_barriers=pack_objs, include_scene=pack_scene)
            write_pak(path, entries)
        except Exception as e:
            log.warning("外部导出失败: %s", e, exc_info=True)
            return str(e)
        finally:
            if staging is not None:
                shutil.rmtree(staging, ignore_errors=True)
        log.info("exported fspak: %s (mode=%s objs=%s gens=%s scene=%s)",
                 path, mode, pack_objs, pack_gens, pack_scene)
        self.dialog = ("info", {"msg": f"已导出到 {path}"})
        return None

    def request_quit(self):
        self.dialog = ("quit_confirm", {"exit_app": False}) if self.dirty else None
        if not self.dialog:
            self._do_quit()

    def on_window_close(self) -> bool:
        """窗口关闭（点 X / Alt+F4）拦截钩子：有未保存改动时弹确认框
        并拦下本次关闭（确认框按钮经 exit_app=True 走 request_exit 真正
        退出程序）；干净态放行，由 App 直接退出"""
        if self.dirty:
            self.dialog = ("quit_confirm", {"exit_app": True})
            return True
        return False

    def _do_quit(self, save_first: bool = False, exit_app: bool = False):
        if save_first:
            err = self.save()
            if err:
                self.dialog = ("error", {"msg": err})
                return
        if exit_app:
            # 关窗路径：请求主循环退出（帧外安全点返回，main.py 随后
            # save_all）；不切屏，清掉弹窗防下一帧重开
            self.app.request_exit()
            self.dialog = None
            return
        from .main_menu import MainMenuScreen
        self.app.switch(MainMenuScreen())

    # ---- 事件路由（spec §4.6：want_capture 门控）----
    def handle_event(self, event):
        io = imgui.get_io()
        if event.type == pygame.MOUSEWHEEL:
            if io.want_capture_mouse:
                return
            # 沿视线前后（每格 2m；event.y=±1）
            q = self.cam_quat_now()
            fwd = q * glm.vec3(0, 0, -1)
            self.cam_pos += fwd * (event.y * 2.0)
        elif event.type == pygame.MOUSEBUTTONDOWN:
            if io.want_capture_mouse:
                return
            if event.button == 2:        # 中键：旋转（Shift=平移）
                if self._drag is not None and self._drag[0] == "gizmo":
                    return   # 手柄拖拽中不覆盖：丢弃含 before/snap0 的 st 会
                             # 让已施加的变换沦为无撤销记录的孤儿态
                shift = (pygame.key.get_pressed()[pygame.K_LSHIFT]
                         or pygame.key.get_pressed()[pygame.K_RSHIFT])
                self._drag = ("pan" if shift else "cam"), event.pos
            elif event.button == 1:      # 左键：放置/拾取/框选起点
                self._on_left_down(event.pos)
            elif event.button == 3 and self.place is not None:
                self.place = None        # 右键退出放置模式
        elif event.type == pygame.MOUSEMOTION:
            if self._drag is not None:
                self._on_drag_motion(event.pos, event.rel)
        elif event.type == pygame.MOUSEBUTTONUP:
            if event.button == 2 and self._drag and self._drag[0] in ("cam", "pan"):
                self._drag = None
            elif event.button == 1:
                self._gizmo_end()   # 手柄拖拽收尾（非 gizmo 态为无操作）
                if self._drag and self._drag[0] == "box":
                    self._finish_box(event.pos)
        elif event.type == pygame.KEYDOWN:
            if io.want_capture_keyboard:
                return
            self.close_gen_op()          # 任何快捷键=新操作
            self._on_key(event)

    def _on_left_down(self, pos):
        self.close_gen_op()              # 视口点击=新操作：先收口调参会话
        if self.place is not None:
            g = self.ground_hit(*pos)
            if g is not None:
                kind, type_id = self.place
                if kind == "gen":
                    # 生成器：落点=生成位置，转入左下角实时调参（无连续
                    # 放置——再次点击会作为新操作重开会话）
                    err = self.start_gen_op(type_id, g)
                    if err is not None:
                        self.dialog = ("error", {"msg": err})
                    self.place = None
                    return
                obj = self.add_object(kind, type_id, g)
                self.select_only(obj.uid)
                shift = pygame.key.get_pressed()[pygame.K_LSHIFT]
                if not shift:
                    self.place = None    # Shift 按住 → 连续放置
            return
        if self._handle_click(pos) is not None:    # 创建手柄优先于 gizmo
            return
        if self._gizmo_pick(pos) is not None:      # 手柄优先于框选/拾取
            return
        self._drag = ("box", pos)        # 待定：抬键时判点击/框选

    def _finish_box(self, pos):
        self.box_drag_rect = None     # 框选收尾：矩形停绘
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
        """屏幕矩形框选：物件包围盒投影矩形与框选矩形相交即选中。
        生成器组是原子单位——框到任一成员即选整组"""
        rect = (min(p0[0], p1[0]), min(p0[1], p1[1]),
                abs(p1[0] - p0[0]), abs(p1[1] - p0[1]))
        q = self.cam_quat_now()
        hit_gids = set()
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
                gid = getattr(o, "gid", None)
                if gid is not None:
                    hit_gids.add(gid)
        for gid in hit_gids:
            self.selection |= self._group_uids(gid)

    def _on_drag_motion(self, pos, rel):
        kind = self._drag[0]
        if kind == "cam":
            # 引擎约定 Ry(−yaw)：拖右（rel[0]>0）应让视线右转 = yaw 增大
            # （对齐引擎约定时符号未随翻，曾左右反向）
            self.cam_yaw += rel[0] * 0.3       # 绝对角累积（度）
            self.cam_pitch = glm.clamp(self.cam_pitch - rel[1] * 0.3,
                                       -89.0, 89.0)
        elif kind == "pan":
            q = self.cam_quat_now()
            right = q * glm.vec3(1, 0, 0)
            up = q * glm.vec3(0, 1, 0)
            scale = self.cam_pos.y * 0.0026    # 距地面越远平移越快（近似）
            self.cam_pos -= right * rel[0] * scale
            self.cam_pos += up * rel[1] * scale
        elif kind == "gizmo":
            self._gizmo_motion(pos)

    # ---- 手柄（Task 12：移动/旋转/缩放三模式 + Ctrl 精准步进）----
    GIZMO_AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0),
                  "z": (0.0, 0.0, 1.0)}
    AXIS_COL = {"x": (1, 0.3, 0.3, 1), "y": (0.4, 1, 0.4, 1),
                "z": (0.35, 0.55, 1, 1)}

    def _gizmo_anchor(self):
        """手柄锚点=选中包围盒中心（渲染系）"""
        return glm.vec3(*self._selection_center())

    def _gizmo_len(self, anchor, k: float = 1.0) -> float:
        """手柄轴世界长度：恒定屏幕像素（GIZMO_SCREEN_PX）换算；k 为局部
        多选时的缩短系数（多套手柄防视觉过密）"""
        dist = glm.distance(self.cam_pos, anchor)
        return dist * math.tan(math.radians(soup3D.proj_fov / 2)) \
            * (GIZMO_SCREEN_PX / self.view_rect()[3]) * 2.0 * k

    def _selected_transformables(self):
        """选中集合里的可变换物件（uid 从 1 起，不含起飞标记——后者单独走
        _move_takeoff / rotate 分支末尾的 yaw 累加）"""
        return [o for o in self.proj.models + self.proj.checkpoints
                + self.proj.references if o.uid in self.selection]

    def _single_group_anchor(self):
        """选中恰为一个生成器组（全部可变换成员同 gid）时返回组锚点
        （脚本原点世界位置）——旋转/缩放绕脚本原点；其余情形 None。"""
        sel = self._selected_transformables()
        gids = {getattr(o, "gid", None) for o in sel}
        if len(gids) == 1 and next(iter(gids)) is not None:
            g = self._group(gids.pop())
            if g is not None:
                return glm.vec3(*g.pos)
        return None

    def _gizmo_frames(self):
        """手柄框架列表 [(anchor, {轴名: 世界方向 vec3})]：global＝选中
        中心一套世界轴（选中恰为一个生成器组时锚点=组锚点，即脚本原点
        世界位置）；local＝每个可变换物件各一套自身朝向轴（多选各画
        各的，对应「一拖各自朝向」语义）；生成器组成员共享一套组朝向轴
        （锚点=组锚点，用户裁定：所有生成物体共用一套局部坐标系且绕
        脚本原点变换）；无可变换物件（仅选中起飞标记）时局部退回中心
        世界轴。"""
        world = {k: glm.vec3(*v) for k, v in self.GIZMO_AXES.items()}
        if self.gizmo_space != "local":
            ga = self._single_group_anchor()
            return [(ga if ga is not None else self._gizmo_anchor(), world)]
        sel = self._selected_transformables()
        frames = []
        seen_gids = set()
        for o in sel:
            gid = getattr(o, "gid", None)
            if gid is None:
                frames.append((glm.vec3(*o.pos),
                               orient_axes(float(o.yaw)
                                           if isinstance(o, ReferenceObj)
                                           else tuple(o.toward))))
            elif gid not in seen_gids:
                seen_gids.add(gid)
                g = self._group(gid)
                frames.append((glm.vec3(*g.pos) if g is not None
                               else self._gizmo_anchor(),
                               orient_axes(tuple(g.toward) if g is not None
                                           else (1.0, 0.0, 0.0, 0.0))))
        return frames if frames else [(self._gizmo_anchor(), world)]

    def _gizmo_axis_ends(self, anchor, axes, anchor_xy=None,
                         k: float = 1.0) -> "tuple | dict":
        """手柄各轴端点的屏幕坐标（move/scale 的 hover 高亮与 pick 命中
        共用）：axes 为 {轴名: 世界方向 vec3}（世界轴或物件朝向轴）；k 为
        局部多选时的缩短系数（须与 _gizmo_draw 同值——所见即所点）；返回
        (anchor_xy, {轴名: (ex, ey)})；锚点在机后/视锥外返回 (None, {})。"""
        if anchor_xy is None:
            anchor_xy = project_marker((anchor.x, anchor.y, anchor.z),
                                       tuple(self.cam_pos),
                                       self.cam_quat_now(),
                                       soup3D.proj_fov, self.view_rect())
        if anchor_xy is None:
            return None, {}
        L = self._gizmo_len(anchor, k)
        ends = {}
        for name, axis in axes.items():
            tip = anchor + axis * L
            xy = project_marker((tip.x, tip.y, tip.z), tuple(self.cam_pos),
                                self.cam_quat_now(), soup3D.proj_fov,
                                self.view_rect())
            if xy is not None:
                ends[name] = xy
        return anchor_xy, ends

    def _gizmo_hit(self, pos, tol: float):
        """手柄屏幕命中（hover 与 pick 共用同一判定＝所见即所点）：
        move/scale＝「锚→端点」线段；rotate＝画出的投影圆折线（与
        _gizmo_draw 同半径 0.8·L·k、同 circle_points 几何——旧实现判
        「锚→轴端点」的不可见辐条，看得见的圆环点不中、圆心空白处反而
        命中）。遍历所有手柄框架，命中返回 (框架序号, anchor, axes, 轴名)，
        未命中 None。"""
        frames = self._gizmo_frames()
        k = 0.66 if len(frames) > 1 else 1.0
        for fi, (anchor, axes) in enumerate(frames):
            if self.gizmo == "rotate":
                polys = {}
                for name, axis in axes.items():
                    pts = []
                    for p in circle_points(anchor, axis,
                                           self._gizmo_len(anchor, k) * 0.8):
                        xy = project_marker((p.x, p.y, p.z),
                                            tuple(self.cam_pos),
                                            self.cam_quat_now(),
                                            soup3D.proj_fov, self.view_rect())
                        if xy is not None:
                            pts.append(xy)
                    if len(pts) >= 2:
                        polys[name] = pts
                hit = polyline_screen_hit(polys, pos[0], pos[1], tol)
            else:
                anchor_xy, ends = self._gizmo_axis_ends(anchor, axes, k=k)
                if anchor_xy is None:
                    continue
                hit = axis_screen_hit(anchor_xy, ends, pos[0], pos[1], tol)
            if hit is not None:
                return fi, anchor, axes, hit
        return None

    def _gizmo_hover(self) -> "tuple | None":
        """鼠标悬停的 (框架序号, 轴名)（与 pick 同一命中判定 u(10)）：选中
        非空、非拖拽、鼠标不在 UI 上时才判定；用于绘制高亮。"""
        if not self.selection or self._drag is not None:
            return None
        if imgui.get_io().want_capture_mouse:
            return None
        info = self._gizmo_hit(pygame.mouse.get_pos(), u(10))
        return None if info is None else (info[0], info[3])

    def _gizmo_pick(self, pos) -> "str | None":
        """左键按下时的手柄命中（所见即所点：move/scale=三轴线段；
        rotate=画出的投影圆折线）。
        遍历所有手柄框架（global=中心世界轴一套；local=各物件自身朝向轴），
        命中返回轴名并存 _drag 起点快照，未命中 None。
        snap0 第 2 槽：模型/检查点存 toward 四元数、参考图存 yaw 度数
        （ReferenceObj 无 toward 字段，简报原样必 AttributeError——实现修正）。
        st 额外存坐标系语义：space=当时模式；axes=命中框架的轴（拖拽度量
        基准）；apply_axes=各物件的施加轴（局部=各自 snap0 朝向的局部轴，
        全局=世界轴；起飞标记无朝向恒世界轴）。"""
        if not self.selection:
            return None
        info = self._gizmo_hit(pos, u(10))
        if info is None:
            return None
        _, anchor, axes, hit = info
        # 记录拖拽起点快照（before）与轴（snap0 按 uid 存 pos/朝向/size
        # 三元组；tk0 存起飞位姿起点——移动/旋转均从起点绝对重算，若加在
        # 当前值上，多次 motion 事件会累加漂移，与 snap0 绝对语义不一致）。
        # 局部模式的施加轴从 snap0 朝向起算：拖拽中 toward 在变，实时取
        # 会让移动/旋转的参考系跟着转
        objs = self._selected_transformables()
        snap0 = {o.uid: (tuple(o.pos),
                         float(o.yaw) if isinstance(o, ReferenceObj)
                         else tuple(o.toward), tuple(o.size))
                 for o in objs}
        # 组元数据起点（拖拽中绝对重算 GenGroup 的 pos/toward/scale——
        # 组变换全程留痕，编辑重生成才能保留）
        g0 = {}
        for o in objs:
            gid = getattr(o, "gid", None)
            if gid is not None and gid not in g0:
                g = self._group(gid)
                if g is not None:
                    g0[gid] = (tuple(g.pos), tuple(g.toward),
                               float(g.scale))
        if self.gizmo_space == "local":
            apply_axes = {}
            for o in objs:
                gid = getattr(o, "gid", None)
                g = self._group(gid) if gid is not None else None
                # 组员统一用组朝向轴（共用局部坐标系）；其余用自身 snap0 朝向
                base = tuple(g.toward) if g is not None else snap0[o.uid][1]
                apply_axes[o.uid] = {k: (v.x, v.y, v.z)
                                     for k, v in orient_axes(base).items()}
        else:
            apply_axes = {uid: dict(self.GIZMO_AXES) for uid in snap0}
        apply_axes[TAKEOFF_UID] = dict(self.GIZMO_AXES)
        self._drag = ("gizmo", {"axis": hit,
                                "space": self.gizmo_space,
                                "axes": {k: (v.x, v.y, v.z)
                                         for k, v in axes.items()},
                                "apply_axes": apply_axes,
                                "g0": g0,
                                "before": project_state(self.proj),
                                "snap0": snap0,
                                "tk0": tuple(self.proj.takeoff),
                                "anchor": (anchor.x, anchor.y, anchor.z),
                                "s0": self._axis_s((anchor.x, anchor.y,
                                                    anchor.z),
                                                   axes[hit], pos),
                                "m0": tuple(pos),   # 缩放比例的屏幕基准
                                "a0": None})
        return hit

    def _axis_s(self, anchor, axis, pos):
        """鼠标射线在手柄轴上最近点的**轴向参数 s**（位移度量）。
        axis 为该轴的世界方向 vec3（世界轴或物件朝向轴）。
        不可用射线深度 t：轴指向相机时符号反转（拖反）、轴⊥视线时几乎
        不动（拖不动）——见 editor/picking.axis_drag_s 推导。"""
        origin, d = self._ray(*pos)
        return axis_drag_s(anchor, axis, origin, d)

    def _gizmo_motion(self, pos):
        """拖拽中：按模式/坐标系应用变换（实时；松手才入撤销栈）。
        度量基准=命中框架的轴 st["axes"]；各物件的施加轴=st["apply_axes"]
        （局部模式各物件不同，全局/起飞标记恒世界轴）。"""
        st = self._drag[1]
        axis_name = st["axis"]
        axis = glm.vec3(*st["axes"][axis_name])
        anchor = glm.vec3(*st["anchor"])
        ctrl = pygame.key.get_pressed()[pygame.K_LCTRL]
        objs = self._selected_transformables()
        local = st["space"] == "local"
        if self.gizmo == "move":
            s = self._axis_s(st["anchor"], axis, pos)
            delta = s - st["s0"]
            if ctrl:
                delta = quantize(delta, CTRL_MOVE_STEP)
            for o in objs:
                if o.uid == TAKEOFF_UID:    # 防御：objs 实际不含起飞标记
                    continue
                a = glm.vec3(*st["apply_axes"][o.uid][axis_name])
                p0 = glm.vec3(*st["snap0"][o.uid][0])
                o.pos = tuple(p0 + a * delta)
                self.apply_transform(o)
            self._move_takeoff(st, glm.vec3(
                *st["apply_axes"][TAKEOFF_UID][axis_name]) * delta)
            for gid in st["g0"]:             # 组锚点跟随（重生成保留位置）
                g = self._group(gid)
                if g is None:
                    continue
                # 锚点沿该组施加轴平移（与成员同式同轴：局部模式各组朝向
                # 不同，不能用框架轴；vec3+标量会广播污染非拖拽轴分量——
                # 手柄标记由 GenGroup.pos 换算，会随锚点相对组漂走）
                axis_g = next(
                    (st["apply_axes"][o.uid][axis_name] for o in objs
                     if getattr(o, "gid", None) == gid
                     and o.uid in st["apply_axes"]), None)
                if axis_g is None:
                    continue
                p = glm.vec3(*st["g0"][gid][0]) + glm.vec3(*axis_g) * delta
                g.pos = (p.x, p.y, p.z)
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
            # 角度差先 wrap 到 (-π, π]：裸差在跨 ±π 支点瞬间会突跳 2π
            # （控制器裁定，简报为裸差）
            a_diff = (a - st["a0"] + math.pi) % (2.0 * math.pi) - math.pi
            deg = glm.degrees(a_diff)
            # 轴朝向相机与否决定旋向：dot≥0（轴指向相机）时屏幕角正方向
            # （y 向下=视觉顺时针）与右手系正旋转（视觉逆时针）相反，取 -1；
            # 反之取 +1（审查修正：原两支恰好写反，旋向恒反向）
            view_dir = glm.normalize(self.cam_pos - anchor)
            sign = -1.0 if glm.dot(axis, view_dir) >= 0 else 1.0
            deg *= sign
            if ctrl:
                deg = quantize(deg, 15.0)
            for o in objs:
                if o.uid == TAKEOFF_UID:    # 防御：objs 实际不含起飞标记
                    continue
                q0 = st["snap0"][o.uid][1]
                if isinstance(q0, float):
                    # 参考图无 toward：仅 Y 轴旋转改 yaw（x/z 对贴地图无意义）
                    if axis_name == "y":
                        o.yaw = q0 + deg
                    continue
                gid = getattr(o, "gid", None)
                if gid is not None and gid in st["g0"]:
                    # 生成器组成员=刚体：绕锚点公转（pos+toward 一起变换），
                    # 局部/全局一致——拖组框架时轴即组局部轴
                    qd = glm.angleAxis(glm.radians(deg),
                                       glm.normalize(axis))
                    o.toward = _qmul_tuple(qd, q0)
                    o.pos = tuple(anchor + qd
                                  * (glm.vec3(*st["snap0"][o.uid][0])
                                     - anchor))
                elif local:
                    # 局部：各自绕自身局部轴原地自旋（位置不动；单选时锚点
                    # =自身 pos，与全局行为退化一致）
                    ao = glm.normalize(glm.vec3(
                        *st["apply_axes"][o.uid][axis_name]))
                    o.toward = _qmul_tuple(
                        glm.angleAxis(glm.radians(deg), ao), q0)
                else:
                    qd = glm.angleAxis(glm.radians(deg),
                                       glm.normalize(axis))
                    o.toward = _qmul_tuple(qd, q0)
                    o.pos = tuple(anchor + qd
                                  * (glm.vec3(*st["snap0"][o.uid][0])
                                     - anchor))
                self.apply_transform(o)
            # 组朝向/锚点同步更新（从 g0 绝对重算——组的共用局部坐标系
            # 随转；锚点是脚本原点这一刚体定点，随公转同变换）
            qd = glm.angleAxis(glm.radians(deg), glm.normalize(axis))
            for gid, meta in st["g0"].items():
                g = self._group(gid)
                if g is not None:
                    g.toward = _qmul_tuple(qd, meta[1])
                    p = anchor + qd * (glm.vec3(*meta[0]) - anchor)
                    g.pos = (p.x, p.y, p.z)
            # 起飞标记旋转只取 yaw 分量（x/z 轴旋转对 yaw 无意义，忽略）；
            # 从 tk0 绝对重算（简报原样加在当前值上，多次 motion 会累加漂移）
            if TAKEOFF_UID in self.selection and axis_name == "y":
                self.proj.takeoff = (*st["tk0"][:3], st["tk0"][3] + deg)
        elif self.gizmo == "scale":
            # 缩放比例用屏幕距离比（鼠标到锚点投影的距离 / 起拖时距离）：
            # 轴向参数 s 在锚点附近≈0 不可作分母，射线深度 t 的比值恒≈1
            anchor_xy = project_marker((anchor.x, anchor.y, anchor.z),
                                       tuple(self.cam_pos),
                                       self.cam_quat_now(),
                                       soup3D.proj_fov, self.view_rect())
            if anchor_xy is None:
                return
            d0 = math.hypot(st["m0"][0] - anchor_xy[0],
                            st["m0"][1] - anchor_xy[1])
            d1 = math.hypot(pos[0] - anchor_xy[0], pos[1] - anchor_xy[1])
            if d0 < 2.0:
                return                      # 起拖点贴锚点：比例无意义
            f = d1 / d0
            if not local:
                # 全局：统一比例缩放全部 size 分量（模型 3/检查点·参考图 2）
                # + 位置相对锚点（选中集合中心）缩放——多选整组如刚体缩放
                for o in objs:
                    if o.uid == TAKEOFF_UID:    # 防御：objs 不含起飞标记
                        continue
                    s0 = st["snap0"][o.uid][2]
                    if ctrl:
                        o.size = tuple(max(0.05, quantize(v * f, 0.1))
                                       for v in s0)
                    else:
                        o.size = tuple(max(0.05, v * f) for v in s0)
                    p0 = glm.vec3(*st["snap0"][o.uid][0])
                    o.pos = tuple(anchor + (p0 - anchor) * f)
                    self.apply_transform(o)
                for gid, meta in st["g0"].items():   # 组缩放/锚点留痕
                    g = self._group(gid)
                    if g is not None:
                        g.scale = max(0.05, meta[2] * f)
                        p = anchor + (glm.vec3(*meta[0]) - anchor) * f
                        g.pos = (p.x, p.y, p.z)
                if TAKEOFF_UID in self.selection:   # 起飞位姿：仅位置缩放
                    tp = anchor + (glm.vec3(*st["tk0"][:3]) - anchor) * f
                    self.proj.takeoff = (tp.x, tp.y, tp.z, st["tk0"][3])
                return
            # 局部：沿单根局部轴只改对应 size 分量（位置不动）；生成器组
            # 例外——单轴缩放对组无效，任何轴都是整体等比缩放（同全局语义）
            for o in objs:
                if o.uid == TAKEOFF_UID:    # 防御：objs 实际不含起飞标记
                    continue
                s0 = st["snap0"][o.uid][2]
                gid = getattr(o, "gid", None)
                if gid is not None and gid in st["g0"]:
                    # 组：全分量 ×f + 位置绕锚点缩放
                    if ctrl:
                        o.size = tuple(max(0.05, quantize(v * f, 0.1))
                                       for v in s0)
                    else:
                        o.size = tuple(max(0.05, v * f) for v in s0)
                    p0 = glm.vec3(*st["snap0"][o.uid][0])
                    o.pos = tuple(anchor + (p0 - anchor) * f)
                    self.apply_transform(o)
                    continue
                elif isinstance(o, ReferenceObj):
                    # 参考图 size=(面内 x, z)：x/z 轴各缩对应分量，y 轴无意义
                    idx = {"x": 0, "z": 1}.get(axis_name)
                else:
                    # 模型 3 分量逐轴；检查点 2 分量（局部 x/y），z 轴越界跳过
                    idx = {"x": 0, "y": 1, "z": 2}.get(axis_name)
                if idx is None or idx >= len(s0):
                    continue
                # 只动被缩分量（Ctrl 量化也只作用于它，未触碰的轴不变）
                v = max(0.05, quantize(s0[idx] * f, 0.1)) if ctrl \
                    else max(0.05, s0[idx] * f)
                o.size = s0[:idx] + (v,) + s0[idx + 1:]
                self.apply_transform(o)
            for gid, meta in st["g0"].items():   # 组缩放/锚点留痕
                g = self._group(gid)
                if g is not None:
                    g.scale = max(0.05, meta[2] * f)
                    p = anchor + (glm.vec3(*meta[0]) - anchor) * f
                    g.pos = (p.x, p.y, p.z)

    def _move_takeoff(self, st, delta):
        """选中含起飞标记时，移动同步 takeoff（从 tk0 绝对重算；旋转仅取
        yaw 分量，在 rotate 分支末尾内联处理）"""
        if TAKEOFF_UID not in self.selection:
            return
        tk = st["tk0"]
        self.proj.takeoff = (tk[0] + delta.x, tk[1] + delta.y,
                             tk[2] + delta.z, tk[3])

    def _gizmo_end(self):
        """松开左键（_finish_box 分支前调用）：有位移才入撤销栈
        （push 内部 before==after 时不入栈）。"""
        if self._drag and self._drag[0] == "gizmo":
            st = self._drag[1]
            self._drag = None
            self.undo.push("变换", st["before"], project_state(self.proj))

    def _gizmo_draw(self, view, proj):
        """手柄线段（渲染系 → LinePainter）。move/scale=三轴；rotate=三圈
        （每圈 32 段折线近似）。局部多选＝每物件一套、长度缩至 2/3 防过密。
        悬停轴高亮（提亮+加粗）；depth=False 关深度测试——手柄任何情况下
        不被场景/障碍物遮挡。"""
        if not self.selection:
            return
        frames = self._gizmo_frames()
        k = 0.66 if len(frames) > 1 else 1.0
        hover = self._gizmo_hover()

        def hl(col):                       # 高亮色：向白提亮
            return (min(1.0, c * 0.45 + 0.62) for c in col[:3])

        normal, hot = [], []
        for fi, (anchor, axes) in enumerate(frames):
            L = self._gizmo_len(anchor, k)
            for name, col in self.AXIS_COL.items():
                axis = axes[name]
                if self.gizmo in ("move", "scale"):
                    tip = anchor + axis * L
                    if hover == (fi, name):
                        hot += (anchor.x, anchor.y, anchor.z, *hl(col), 1.0,
                                tip.x, tip.y, tip.z, *hl(col), 1.0)
                    else:
                        normal += (anchor.x, anchor.y, anchor.z, *col,
                                   tip.x, tip.y, tip.z, *col)
                else:                      # rotate：轴正交圆
                    # 几何取自 picking.circle_points（与 _gizmo_hit 命中
                    # 同源——所见即所点；基向量推导见该函数）
                    c = (*hl(col), 1.0) if hover == (fi, name) else col
                    tgt = hot if hover == (fi, name) else normal
                    pts = circle_points(anchor, axis, L * 0.8)
                    for a_, b_ in zip(pts, pts[1:]):
                        tgt += (a_.x, a_.y, a_.z, *c, b_.x, b_.y, b_.z, *c)
        if self._lines is not None:
            if normal:
                self._lines.draw(normal, view, proj, width=u(2), depth=False)
            if hot:
                self._lines.draw(hot, view, proj, width=u(3.5), depth=False)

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
            if self._drag and self._drag[0] == "gizmo":
                return    # 拖拽中禁 undo/redo：snap0 引用旧实例，中途换栈必错
            if mod & pygame.KMOD_SHIFT:
                self.undo.redo(self.proj)
            else:
                self.undo.undo(self.proj)
            self.rebuild_render_models()
            self.selection &= {o.uid for o in self.proj.models
                               + self.proj.checkpoints
                               + self.proj.references} | {TAKEOFF_UID}
        elif k == pygame.K_a and mod & pygame.KMOD_CTRL:
            if self._drag and self._drag[0] == "gizmo":
                return    # 拖拽中禁全选：变换目标集合突变
            if mod & pygame.KMOD_SHIFT:        # 全不选
                self.clear_selection()
            else:                              # 全选（物件+起飞标记）
                self.selection = {o.uid for o in self.proj.models
                                  + self.proj.checkpoints
                                  + self.proj.references} | {TAKEOFF_UID}
        elif k == pygame.K_c and mod & pygame.KMOD_CTRL:
            if self._drag and self._drag[0] == "gizmo":
                return    # 拖拽中禁复制：拷走的是半变换中间态
            self.copy_selected()
        elif k == pygame.K_v and mod & pygame.KMOD_CTRL:
            if self._drag and self._drag[0] == "gizmo":
                return    # 拖拽中禁粘贴：改列表即改 snap0 语义
            self.paste(self.ground_hit(*pygame.mouse.get_pos()))
        elif k == pygame.K_DELETE:
            if self._drag and self._drag[0] == "gizmo":
                return    # 拖拽中禁删除：会造出跨删除的撤销单元
            self.delete_selected()
        elif k == pygame.K_ESCAPE:
            self.place = None
            self.clear_selection()
