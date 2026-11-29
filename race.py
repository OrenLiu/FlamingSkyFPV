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
BEEP_FREQ = 392.00        # 发令声频率（三角波）Hz
FINAL_BEEP_FREQ = 783.99  # 终声频率 Hz
BEEP_DUR = 1.0            # 每声时长（秒）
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
