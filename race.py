"""竞速逻辑（三期）：检查点穿越几何、marker 屏幕投影、发令常量。

纯逻辑模块：标准库 + glm，不 import 渲染/UI/pybullet。检查点几何为
bullet 系三元组 (origin, normal, verts)——来自 track_loader：
- normal=局部 +Z 旋转后的世界法线；正向穿越 = 有符号距离 −→+（−Z 侧穿向
  +Z 侧，用户裁定）；
- verts=检查点多边形世界顶点。
时间线常量供 audio/flight 共享（单一事实源）。"""
import math

import glm

# ---- 发令声/发令时间线常量（todo.md 三期；用户裁定抢跑阈值） ----
BEEP_FREQ = 440.00        # 发令声频率（三角波）Hz
FINAL_BEEP_FREQ = 880.00  # 终声频率 Hz
BEEP_DUR = 0.125          # 前三声时长（秒，1/8s 短音）
FINAL_BEEP_DUR = 0.5      # 终声时长（秒）
BEEP_GAP = 1.0            # 声间隔（秒）——三声每秒一声
FALSE_START_DIST = 0.5    # 抢跑判罚位移阈值（米）
FINAL_DELAY_MIN = 0.1     # 终声随机延迟下限（秒）
FINAL_DELAY_MAX = 3.0     # 终声随机延迟上限（秒）


def signed_dist(point, origin, normal) -> float:
    """点相对平面的有符号距离（normal 指向 + 侧）"""
    return ((point[0] - origin[0]) * normal[0]
            + (point[1] - origin[1]) * normal[1]
            + (point[2] - origin[2]) * normal[2])


def _polygon_uv(verts, normal):
    """平面内正交基：u=首边方向归一化，v=n×u（点在多边形判定投影用）"""
    ux = verts[1][0] - verts[0][0]
    uy = verts[1][1] - verts[0][1]
    uz = verts[1][2] - verts[0][2]
    l = math.sqrt(ux * ux + uy * uy + uz * uz) or 1.0
    u = (ux / l, uy / l, uz / l)
    v = (normal[1] * u[2] - normal[2] * u[1],
         normal[2] * u[0] - normal[0] * u[2],
         normal[0] * u[1] - normal[1] * u[0])
    return u, v


def point_in_polygon(point, verts, u, v) -> bool:
    """射线法：point/verts 先投影到 (u,v) 平面基"""
    def to2(p):
        return (p[0] * u[0] + p[1] * u[1] + p[2] * u[2],
                p[0] * v[0] + p[1] * v[1] + p[2] * v[2])
    x, y = to2(point)
    poly = [to2(p) for p in verts]
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def crosses_forward(prev, cur, origin, normal, verts) -> bool:
    """−Z→+Z 方向穿越门平面且交点在多边形内 → True。

    解析线段-平面求交：无离散检测隧穿盲区（30 m/s × 1/60 tick = 0.5 m
    仍在 prev→cur 段内）。d0<0≤d1 为正向穿越判据（反向/同侧均 False）。
    """
    d0 = signed_dist(prev, origin, normal)
    d1 = signed_dist(cur, origin, normal)
    if not (d0 < 0.0 <= d1):
        return False
    t = d0 / (d0 - d1)
    hit = tuple(prev[i] + t * (cur[i] - prev[i]) for i in range(3))
    u, v = _polygon_uv(verts, normal)
    return point_in_polygon(hit, verts, u, v)


def project_marker(center_r, cam_pos, cam_quat, fov_y_deg, view_rect):
    """世界点（渲染系）→ 屏幕像素坐标；机后/视锥外返回 None。

    view 与引擎 camera.update() 同式（lookAt(pos, pos+q·(0,0,-1), q·(0,1,0))）；
    投影为 gluPerspective 等价的 glm.perspective。view_rect=(x,y,w,h) 为
    3D 上屏矩形（letterbox 黑边下的 _scale_rect，或全窗）。
    """
    forward = cam_quat * glm.vec3(0, 0, -1)
    up = cam_quat * glm.vec3(0, 1, 0)
    eye = glm.vec3(*cam_pos)
    view = glm.lookAt(eye, eye + forward, up)
    x, y, w, h = view_rect
    proj = glm.perspective(glm.radians(fov_y_deg), w / h, 0.1, 1024.0)
    clip = proj * view * glm.vec4(*center_r, 1.0)
    if clip.w <= 1e-6:
        return None
    ndc_x, ndc_y = clip.x / clip.w, clip.y / clip.w
    if abs(ndc_x) > 1.0 or abs(ndc_y) > 1.0:
        return None
    return (x + (ndc_x * 0.5 + 0.5) * w,
            y + (1.0 - (ndc_y * 0.5 + 0.5)) * h)
import random


class RaceState:
    """竞速状态机：idle → countdown → racing → finished；countdown → dq。

    全时间线走仿真时钟（Esc 暂停即暂停比赛与发令，设计 §4.2）。时间线：
    beep1@t0、beep2@t0+1s、beep3@t0+2s（各 1/8s 短音）、终声@t0+3s+rand(0.1,3)
    （0.5s 长音）；
    racing 自终声起跳。发令期间（countdown 全程）机体距 takeoff 位移
    > FALSE_START_DIST（0.5m，用户裁定）→ dq 抢跑。
    穿门只对「当前目标门」判定（其余门忽略）。穿门序列为整场展平序列 _seq
    （构造时按 laps 展开），_lap_marks 记录圈结算的穿门计数（1 起）。
    start_is_end 语义（用户 2026-12-01 修正）：首门即每圈末门——首圈起步先穿
    门 0，此后每圈 = 门 1..n-1 + 尾门 0，圈边界的一次门 0 穿越同时结算上一圈
    并开始下一圈（不重复穿门起步）；末圈尾门穿越即完赛。非 start_is_end：
    每圈 = 门 0..n-1，圈末门穿越结算一圈。
    """

    def __init__(self, geoms, laps, start_is_end, takeoff_pos, rng=None):
        self._geoms = list(geoms)
        self._laps = max(1, int(laps))
        base = list(range(len(self._geoms)))
        if start_is_end and base:
            # 共享首门：整场 = [0] + (门1..n-1 + 尾门0) × laps；圈结算于
            # 每块末尾（第 1+k·n 次穿越），末圈尾门=完赛
            per_lap = base[1:] + [0]
            self._seq = [0] + per_lap * self._laps
            self._lap_marks = {1 + k * len(per_lap)
                               for k in range(1, self._laps + 1)}
        else:
            self._seq = base * self._laps
            self._lap_marks = {k * len(base)
                               for k in range(1, self._laps + 1)}
        self._takeoff = tuple(float(v) for v in takeoff_pos[:3])
        self._rng = rng if rng is not None else random.Random()
        self.state = "idle"
        self.lap_times = []
        self.total_time = None
        self._t0 = None
        self._mi = 0            # 已播音数（0..3 短声）
        self._final_t = None    # 终声（=开赛）时刻
        self._prev = None       # 上一 tick 机体位置（穿门线段起点）
        self._ptr = 0           # 全局穿门指针（展平多圈序列）
        self._race_t0 = None
        self._lap_t0 = None

    def start(self, sim_time: float):
        """任意态 → countdown（重置全部进度、重抽终声延迟）"""
        self.state = "countdown"
        self.lap_times = []
        self.total_time = None
        self._t0 = sim_time
        self._mi = 0
        self._prev = None
        self._ptr = 0
        self._race_t0 = self._lap_t0 = None
        delay = self._rng.uniform(FINAL_DELAY_MIN, FINAL_DELAY_MAX)
        self._final_t = sim_time + 3.0 * BEEP_GAP + delay

    def update(self, pos, sim_time: float) -> list:
        ev = []
        if self.state == "countdown":
            if math.dist(pos, self._takeoff) > FALSE_START_DIST:
                self.state = "dq"
                return [{"type": "dq", "reason": "抢跑"}]
            while self._mi < 3 and sim_time >= self._t0 + self._mi * BEEP_GAP:
                ev.append({"type": "beep", "final": False})
                self._mi += 1
            if sim_time >= self._final_t:
                self.state = "racing"
                self._prev = tuple(float(v) for v in pos[:3])
                self._race_t0 = self._lap_t0 = self._final_t
                ev.append({"type": "beep", "final": True})
                ev.append({"type": "race_start", "t": self._final_t})
        elif self.state == "racing":
            # _seq 为整场展平序列：ptr 即索引（无取模回绕）
            cp = self._seq[self._ptr]
            origin, normal, verts = self._geoms[cp]
            if self._prev is not None and crosses_forward(
                    self._prev, pos, origin, normal, verts):
                self._ptr += 1
                ev.append({"type": "gate", "cp": cp, "seq": self._ptr,
                           "total": len(self._seq)})
                if self._ptr in self._lap_marks:
                    lap_time = sim_time - self._lap_t0
                    self._lap_t0 = sim_time
                    self.lap_times.append(lap_time)
                    lap_no = len(self.lap_times)
                    ev.append({"type": "lap", "lap": lap_no, "time": lap_time})
                    if lap_no >= self._laps:
                        self.state = "finished"
                        self.total_time = sim_time - self._race_t0
                        ev.append({"type": "finish", "total": self.total_time})
            self._prev = tuple(float(v) for v in pos[:3])
        return ev

    @property
    def next_gate(self):
        """当前目标门 cp 索引（racing 专用；其余态或已穿完 None）"""
        if self.state != "racing" or self._ptr >= len(self._seq):
            return None
        return self._seq[self._ptr]

    @property
    def gate_progress(self):
        """(当前门序 1 起, 总门数)——HUD「下一门 i/n」"""
        if self.state != "racing" or self._ptr >= len(self._seq):
            return None
        return (self._ptr + 1, len(self._seq))

    @property
    def laps(self):
        return self._laps

    @property
    def lap(self):
        """当前圈（1 起；finished 后 = 完成圈数 + 0）"""
        if self.state == "racing":
            return len(self.lap_times) + 1
        return len(self.lap_times)

    def elapsed(self, sim_time: float):
        """开赛至今秒数（racing/finished 有值，其余 None）"""
        if self.state == "finished":
            return self.total_time
        if self.state == "racing":
            return sim_time - self._race_t0
        return None

    def lap_elapsed(self, sim_time: float):
        """本圈已用时（racing 专用）"""
        if self.state == "racing":
            return sim_time - self._lap_t0
        return None
