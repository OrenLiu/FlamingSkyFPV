"""编辑器拾取几何（3.2）：逆投影、射线求交、框选——纯 glm 数学。

约定与 race.project_marker 同源：view=lookAt(eye, eye+q·(0,0,-1), q·(0,1,0))、
proj=glm.perspective(radians(fov), w/h, 0.1, 1024)。"""
import glm
import math


def cam_quat(yaw_deg: float, pitch_deg: float) -> glm.quat:
    """编辑器相机四元数。约定必须与引擎 s3dm.euler_to_quat 逐位一致：
    R = Ry(−yaw)·Rx(pitch)（roll 恒 0）——camera.turn 走引擎该函数渲染
    场景，此处自算供叠加层/拾取投影；两处不一致时叠加层会相对场景
    反向旋转（yaw 符号差异）并随平移产生视差错位。"""
    qy = glm.angleAxis(glm.radians(-yaw_deg), glm.vec3(0, 1, 0))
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


def axis_drag_t(anchor, axis, ray_o, ray_d) -> float:
    """两直线最近点：返回射线参数 t，使 ray_o+t·ray_d 距 axis 直线
    （过 anchor 方向 axis）最近。注意这是**射线深度**，不是轴向位移——
    手柄拖拽位移请用 axis_drag_s（t 仅作诊断/测试对照）。平行回退 0。"""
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


def axis_drag_s(anchor, axis, ray_o, ray_d) -> float:
    """两直线最近点：返回**轴直线参数 s**（anchor+s·axis 为轴上最近点）。
    手柄移动拖拽的正确位移量——鼠标沿轴的屏幕方向移动时 s 跟随变化，
    与相机在轴的哪一侧无关（射线深度 t 则在轴指向相机时符号反转、
    轴⊥视线时几乎不动，不可作位移量）。驻点方程联立解：
    s = (A·E − B·D)/(A·C − B²)。平行/退化回退 0。"""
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
    return (A * E - B * D) / denom


def screen_angle(px, py, ax, ay) -> float:
    """鼠标绕锚点的屏幕方位角（弧度，屏幕右手系）——旋转手柄角度差用"""
    return math.atan2(py - ay, px - ax)


def quantize(v: float, step: float) -> float:
    """Ctrl 精准模式步进量化（移动 0.5m / 旋转 15° / 缩放 0.1）"""
    return round(v / step) * step


def axis_screen_hit(anchor_xy, axes_endpoints, px, py, tol_px: float):
    """手柄轴屏幕命中：点到「锚→端点」线段的距离 < tol_px 的最近轴。
    axes_endpoints: {axis_name: (ex, ey)}。"""
    ax, ay = anchor_xy
    best, best_d = None, tol_px
    for name, (bx, by) in axes_endpoints.items():
        d = _seg_point_dist(px, py, ax, ay, bx, by)
        if d < best_d:
            best, best_d = name, d
    return best


def _seg_point_dist(px, py, ax, ay, bx, by) -> float:
    """点到线段 (ax,ay)-(bx,by) 的最近距离（参数钳到 [0,1]）"""
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, ((px - ax) * dx
                                                 + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def circle_basis(axis) -> tuple:
    """任意朝向轴的正交基 (u, v)（轴正交圆所在平面）：取与轴夹角足够的
    参考向量，减去轴向分量后单位化（世界轴时与旧绘制逐位一致）。旋转
    手柄的画圈与屏幕命中共用，保证「所见即所点」。"""
    an = glm.normalize(axis if isinstance(axis, glm.vec3)
                       else glm.vec3(*axis))
    u_raw = glm.vec3(0, 1, 0) if abs(an.y) < 0.9 else glm.vec3(1, 0, 0)
    u_ = glm.normalize(u_raw - an * glm.dot(an, u_raw))
    return u_, glm.cross(an, u_)


def circle_points(anchor, axis, radius, segs=32) -> list:
    """轴正交圆的折线点列（闭合，segs+1 个 glm.vec3）：旋转手柄的绘制
    与屏幕命中必须取自同一几何，否则会出现「圆环点不中、辐条反而
    命中」的错位。"""
    u_, v_ = circle_basis(axis)
    a = glm.vec3(*anchor)
    return [a + (u_ * math.cos(i / segs * 2 * math.pi)
                 + v_ * math.sin(i / segs * 2 * math.pi)) * radius
            for i in range(segs + 1)]


def polyline_screen_hit(polylines, px, py, tol_px: float):
    """折线屏幕命中：点到各轴折线（{轴名: [(x,y)...]}）的最短线段距离
    < tol_px 的最近轴（与 axis_screen_hit 同语义，多段推广——旋转手柄
    的投影圆折线命中用）。"""
    best, best_d = None, tol_px
    for name, pts in polylines.items():
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            d = _seg_point_dist(px, py, x1, y1, x2, y2)
            if d < best_d:
                best, best_d = name, d
    return best


def orient_axes(orient, base=None) -> dict:
    """朝向槽 → 局部三轴的世界方向 {名: vec3}（局部手柄用）。orient 为
    toward (w,x,y,z) 四元数元组（模型/检查点）或参考图 yaw 度数（float，
    绕世界 Y）；与 _obj_obb 的朝向语义一致：q 把局部偏映射到世界。"""
    axes = base or {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0),
                    "z": (0.0, 0.0, 1.0)}
    if isinstance(orient, float):
        q = glm.angleAxis(glm.radians(orient), glm.vec3(0, 1, 0))
    else:
        q = glm.quat(*orient)
    return {k: q * glm.vec3(*v) for k, v in axes.items()}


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
    """OBB 12 棱线段（选中高亮/占位线框共用）。
    obb_corners 顶点为二进制计数序（sz 最快变）：0..7 = (-,-,-)..(+,+,+)，
    棱=仅一位符号翻转的顶点对；勿按“面环形序”索引——那会把 (1,2)/(3,0)
    等对角顶点对连成侧面对角线（选中框侧面呈 X 形状的根因）。"""
    cs = obb_corners(center, half, quat)
    edges = [(0, 1), (2, 3), (4, 5), (6, 7),     # z 棱（sz 翻转）
             (0, 2), (1, 3), (4, 6), (5, 7),     # y 棱（sy 翻转）
             (0, 4), (1, 5), (2, 6), (3, 7)]     # x 棱（sx 翻转）
    out = []
    for i, j in edges:
        a, b = cs[i], cs[j]
        out += (a.x, a.y, a.z, *col, b.x, b.y, b.z, *col)
    return out


def takeoff_segments(takeoff, selected) -> list:
    """起飞标记：十字（1.2m）+ 朝向箭头。箭头指向机头前向 Ry(yaw)·(+X)——
    physics/world.compose_camera_quat 权威事实：机头在渲染系为 +X（相机
    以 Ry(−90°) 把 −Z 对到机头）。曾先后误画 +Z / −Z，各偏 90°；选中黄/
    未选白"""
    x, y, z, yaw = takeoff
    q = glm.angleAxis(glm.radians(yaw), glm.vec3(0, 1, 0))
    col = (1.0, 0.9, 0.2, 1.0) if selected else (1, 1, 1, 0.9)
    cx = [(-0.6, 0, 0), (0.6, 0, 0), (0, 0, -0.6), (0, 0, 0.6)]
    ar = [(2.0, 0, 0), (1.4, 0, 0.3), (2.0, 0, 0), (1.4, 0, -0.3)]
    out = []
    pts = [glm.vec3(x, y, z) + q * glm.vec3(*p) for p in cx + ar]
    for a, b in [(0, 1), (2, 3), (4, 5), (6, 7)]:
        out += (pts[a].x, pts[a].y, pts[a].z, *col,
                pts[b].x, pts[b].y, pts[b].z, *col)
    return out
