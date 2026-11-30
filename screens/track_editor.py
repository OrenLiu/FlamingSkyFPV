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
from project_store import CheckpointObj, ModelObj, Project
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
        self._scene_model = None
        self.invalid_barrier_names.clear()   # enter 的 _load_assets 会重收集
        self.invalid_cp_names.clear()
        self.invalid_gen_ids.clear()
        self.enter(self.app)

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
