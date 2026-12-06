"""赛道编辑器 imgui 面板（3.2）：工具栏/检查点列表/选中信息/物件栏/
文件选择器/弹窗。状态全部在 TrackEditorScreen 上，本模块纯绘制+回调。
FileDialog 已随 Task 15 加入；draw_popups（保存/导出/退出/错误弹窗）已随
Task 16 加入。"""
import copy
import math

import glm
import imgui
from ui_scale import u

from editor.commands import project_state
from project_store import (CheckpointObj, ModelObj, auto_pid, import_asset)
from screens.track_editor import TAKEOFF_UID, snap3

CP_FOOTER_H = 46  # 检查点面板底部开关行高（分隔线+复选框，含内边距；
                  # 子区域高度扣除用，与无人机参数页固定底条同款模式）


def draw_ui(ed):
    draw_menu_bar(ed)
    draw_ref_bar(ed)
    draw_cp_panel(ed)
    draw_sel_panel(ed)
    draw_object_bar(ed)
    draw_cp_markers(ed)          # 序号/箭头屏幕标注（背景层）
    if ed.box_drag_rect:         # 框选矩形（背景层，Task 11 记录）
        _draw_box_rect(ed)
    draw_gen_op_panel(ed)        # 生成器实时调参浮窗（左下角，Blender 式；
                                 # 新建与编辑既有组同款，用户裁定）
    draw_file_dialog(ed)         # 文件选择器（参考图/贴图选图，Task 15）
    draw_popups(ed)              # 保存/导出/退出/错误弹窗（Task 16）


def draw_menu_bar(ed):
    """顶部主菜单栏（用户裁定）：文件（保存/另存为/导出/退出）、检查点
    （显示模式）、手柄（三模式）三菜单；参考图控件保留为下方细条
    （draw_ref_bar）。菜单栏高度写入 ed._menu_h 供各面板让位。"""
    if imgui.begin_main_menu_bar():
        if imgui.begin_menu("文件"):
            if imgui.menu_item("保存", None, False,
                               hasattr(ed, "save"))[0]:
                ed.save()
            if imgui.menu_item("另存为…")[0]:
                ed.close_gen_op()      # 新操作：先收口实时调参会话
                ed.dialog = ("save_as", {"name": ed.proj.name})
            if imgui.menu_item("导出为赛道…")[0]:
                ed.close_gen_op()
                ed.dialog = ("export", {"name": ed.proj.name})
            imgui.separator()
            # 外部导出组（fspak）：两项相邻成组，与常规保存/导出以线分隔
            if imgui.menu_item("另存为(外部)…")[0]:
                ed.close_gen_op()
                ed.dialog = ("export_pak", {"mode": "project"})
            if imgui.menu_item("导出为赛道(外部)…")[0]:
                ed.close_gen_op()
                ed.dialog = ("export_pak", {"mode": "track"})
            imgui.separator()
            if imgui.menu_item("退出", None, False,
                               hasattr(ed, "request_quit"))[0]:
                ed.close_gen_op()
                ed.request_quit()
            imgui.end_menu()
        # 栏内读窗口高（菜单栏真实高度，含缩放）——面板据此下移
        ed._menu_h = imgui.get_window_height()
        imgui.end_main_menu_bar()


def draw_ref_bar(ed):
    """菜单栏下方的参考图细条（用户裁定：参考图相关选项暂不并入菜单）：
    添加参考图（**系统**文件窗）/透明度滑条/覆盖方式切换。"""
    io = imgui.get_io()
    menu_h = getattr(ed, "_menu_h", u(24))
    imgui.set_next_window_position(0, menu_h)
    imgui.set_next_window_size(io.display_size.x, u(34))
    imgui.push_style_color(imgui.COLOR_WINDOW_BACKGROUND, 0.08, 0.08, 0.10, 0.9)
    imgui.begin("##editor_refbar",
                flags=imgui.WINDOW_NO_TITLE_BAR | imgui.WINDOW_NO_MOVE
                | imgui.WINDOW_NO_RESIZE | imgui.WINDOW_NO_COLLAPSE)
    imgui.set_cursor_pos((u(8), u(2)))
    # 检查点/手柄循环切换按钮（用户裁定：与参考图工具同一行）——点一下
    # 换下一个状态，按钮文案显示当前状态
    CP_MODES = ("index", "arrow")
    CP_LABELS = {"index": "序号", "arrow": "箭头"}
    cur = CP_MODES.index(ed.cp_display) if ed.cp_display in CP_MODES else 0
    if imgui.button(f"检查点:{CP_LABELS[CP_MODES[cur % 2]]}"):
        ed.cp_display = CP_MODES[(cur + 1) % 2]
    imgui.same_line()
    GZ_MODES = ("move", "rotate", "scale")
    GZ_LABELS = {"move": "移动", "rotate": "旋转", "scale": "缩放"}
    cur = GZ_MODES.index(ed.gizmo) if ed.gizmo in GZ_MODES else 0
    if imgui.button(f"手柄:{GZ_LABELS[GZ_MODES[cur % 3]]}"):
        ed.gizmo = GZ_MODES[(cur + 1) % 3]
    imgui.same_line()
    # 坐标系循环切换：全局=世界轴（缩放统一比例+以选中中心为基准点）；
    # 局部=物体朝向轴（多选各物件各自朝向，一拖向四面八方）
    GZ_SPACES = ("global", "local")
    GZ_SPACE_LABELS = {"global": "全局", "local": "局部"}
    sp = getattr(ed, "gizmo_space", "global")
    cur = GZ_SPACES.index(sp) if sp in GZ_SPACES else 0
    if imgui.button(f"坐标:{GZ_SPACE_LABELS[GZ_SPACES[cur % 2]]}"):
        ed.gizmo_space = GZ_SPACES[(cur + 1) % 2]
    imgui.same_line()
    if imgui.button("添加参考图…", u(112), u(28)):
        ed.open_file_dialog("reference")
    # 作用域=选中的参考图，未选参考图时作用于全部；无参考图时控件无效果。
    refs = ed.proj.references
    target = [r for r in refs if r.uid in ed.selection]
    scope = target if target else refs
    # 撤销入栈裁定（终审 I-2）：滑条/覆盖按钮仅在 scope 恰为单个参考图时
    # 入栈——多选/全部时 ("ref", uid) 键只能记 scope[0] 一份快照，语义不
    # 严谨；多/零个时直改不入栈
    single = len(scope) == 1
    imgui.set_cursor_pos((u(400), u(7)))
    imgui.text("参考图透明度")
    imgui.same_line()
    imgui.push_item_width(u(200))
    changed, op = imgui.slider_float("##refop",
                                     scope[0].opacity if scope else 0.5,
                                     0.0, 1.0, "%.2f")
    imgui.pop_item_width()
    if changed and scope:
        if single:     # 拖动即时生效；首帧记 (opacity, top) 会话快照
            ed.panel_before.setdefault(("ref", scope[0].uid),
                                       (scope[0].opacity, scope[0].top))
        for r in scope:
            r.opacity = op
    # 失焦入栈（is_item_deactivated_after_edit 须紧随滑条项本身调用）
    if single and imgui.is_item_deactivated_after_edit():
        snap = ed.panel_before.pop(("ref", scope[0].uid), None)
        if snap is not None:
            ed.commit_ref_style(scope[0], snap)
    imgui.same_line()
    if imgui.button("覆盖:最上层" if (scope and scope[0].top)
                    else "覆盖:可遮挡", u(120), u(28)):
        if single:
            r0 = scope[0]

            def _flip():
                r0.top = not r0.top
            ed.undo.commit(ed.proj, "切换覆盖方式", _flip)
        else:
            for r in scope:
                r.top = not r.top
    imgui.end()
    imgui.pop_style_color(1)


_TK = {"root": None}

# zenity 过滤器（GTK 原生观感）与 tkinter 过滤器共用这份扩展名清单
_IMG_EXTS = ("*.png", "*.jpg", "*.jpeg", "*.bmp", "*.webp")


def _zenity_open_dialog(title):
    """zenity 文件选择窗（走 GTK，观感与系统一致）。返回路径；
    取消/出错返回 None（取消与失败不区分，均回退由调用方处理）。"""
    import shutil
    import subprocess
    if shutil.which("zenity") is None:
        return None
    try:
        proc = subprocess.run(
            ["zenity", "--file-selection", f"--title={title}",
             "--file-filter=图片 | " + " ".join(_IMG_EXTS),
             "--file-filter=所有文件 | *"],
            capture_output=True, text=True, timeout=3600)
    except (OSError, subprocess.SubprocessError):
        return None
    # zenity 退出码：0=确认（stdout=所选路径），1=取消，5=超时
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def system_open_dialog(title):
    """系统原生文件选择窗：优先 zenity（GTK 原生观感，用户裁定），
    无 zenity 时回退 tkinter askopenfilename。阻塞模态；取消返回
    None。Tk root 模块级缓存复用（反复建/销毁在部分平台不稳）。"""
    path = _zenity_open_dialog(title)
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
        path = filedialog.askopenfilename(
            parent=root, title=title,
            filetypes=[("图片", " ".join(_IMG_EXTS)),
                       ("所有文件", "*.*")])
    finally:
        root.attributes("-topmost", False)
    return str(path) if path else None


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
    """系统原生保存窗（spec 2026-12-04-fspak-export 第 5 节）：zenity 优先
    （--save），tkinter asksaveasfilename 回退。阻塞模态；取消返回 None。
    Tk root 缓存复用（与 system_open_dialog 同一实例）。"""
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


def draw_cp_panel(ed):
    """左上：检查点按穿越序列表（spec §6）——选中同步 / ▲▼ 调序。"""
    y = getattr(ed, "_menu_h", u(24)) + u(38)
    imgui.set_next_window_position(0, y)
    imgui.set_next_window_size(u(300), u(300))
    imgui.begin("检查点",
                flags=imgui.WINDOW_NO_MOVE | imgui.WINDOW_NO_RESIZE)
    # 列表滚动区 + 底部开关常驻：检查点多时子区域内滚，开关留在子区域
    # 外不随滚轮（用户裁定：底部操作区常驻可达）
    imgui.begin_child("cp_list", height=-u(CP_FOOTER_H))
    cps = ed.proj.checkpoints
    for i, c in enumerate(cps):
        selected = c.uid in ed.selection
        if selected:
            imgui.push_style_color(imgui.COLOR_BUTTON, 0.3, 0.45, 0.3, 1)
        name = (ed.cp_defs[c.type].name if c.type in ed.cp_defs
                else c.type)
        # 行宽自洽：按钮+两箭头+间距须 ≤ 内容区（u(300)-2×内边距）——u(226) 时下行箭头被裁
        if imgui.button(f"#{i + 1} {name}", u(200), u(26)):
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
    imgui.end_child()
    # 起始门兼终点门开关（固定底条，子区域外不随滚轮）：数据层
    # start_is_end 已全线贯通（存取/导出/race 圈序），此处仅暴露 UI；
    # 翻转走撤销栈与「切换覆盖方式」同款
    imgui.separator()
    changed, val = imgui.checkbox("起始门兼终点门", ed.proj.start_is_end)
    if changed:
        def _set_start_is_end():
            ed.proj.start_is_end = val
        ed.undo.commit(ed.proj, "起始门兼终点门", _set_start_is_end)
    if imgui.is_item_hovered():
        imgui.set_tooltip("开启后首门同时作为每圈终点门（末圈穿首门即完赛）")
    imgui.end()


def draw_sel_panel(ed):
    """左下：选中物体信息（spec §6）。"""
    imgui.set_next_window_position(0, getattr(ed, "_menu_h", u(24)) + u(346))
    imgui.set_next_window_size(u(300), u(340))
    imgui.begin("选中物体",
                flags=imgui.WINDOW_NO_MOVE | imgui.WINDOW_NO_RESIZE)
    objs = [o for o in ed.proj.models + ed.proj.checkpoints
            + ed.proj.references if o.uid in ed.selection]
    if not objs and TAKEOFF_UID not in ed.selection:
        imgui.text("（未选中）")
    elif len(objs) == 1:
        _draw_single_obj(ed, objs[0])
    elif objs:
        # 恰好选中一个生成器组（组是原子单位，整组选择必然落此分支）：
        # 生成器卡片 + 组级变换编辑（用户裁定）
        gid = _sole_group_gid(objs)
        if gid is not None:
            _draw_group_panel(ed, gid, objs)
        else:
            # 多选分支（简报 else 会让“仅选起飞标记”落进“已选 0 件”——
            # 实现裁定改为 elif，仅起飞标记时只显示下方位姿编辑）
            imgui.text(f"已选 {len(objs)} 件（+起飞标记）"
                       if TAKEOFF_UID in ed.selection
                       else f"已选 {len(objs)} 件")
            if imgui.button("删除所选", u(120), u(28)):
                ed.delete_selected()
            if imgui.button("复制所选", u(120), u(28)):
                ed.copy_selected()
    if TAKEOFF_UID in ed.selection and len(objs) <= 1:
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


def _sole_group_gid(objs) -> "str | None":
    """选中集合恰为一个生成器组时返回其 gid（成员全为模型/检查点、同 gid
    且非 None）；否则 None（普通多选/含参考图）"""
    if not objs or not all(isinstance(o, (ModelObj, CheckpointObj))
                           for o in objs):
        return None
    gids = {o.gid for o in objs}
    return gids.pop() if len(gids) == 1 and next(iter(gids)) is not None \
        else None


def _grp_before(ed, gid) -> None:
    """组级编辑会话首帧登记：panel_before 存编辑前的工程快照（失焦时
    commit_group_edit 入撤销栈）"""
    key = ("grp", gid)
    if key not in ed.panel_before:
        ed.panel_before[key] = project_state(ed.proj)


def _draw_group_panel(ed, gid, objs):
    """选中一个生成器组的面板：件数 + 生成器卡片（改参重生成入口）+
    组级变换（位置=组锚点（脚本原点世界位置）/ 姿态=组朝向 / 整体缩放=
    组累计因子——单轴对组无效）。三控件均经 group_move/rotate/scale
    辅助，组元数据全程同步（编辑重生成保留变换）。"""
    grp = next((g for g in ed.proj.generators if g.gid == gid), None)
    imgui.text(f"生成器组：{len(objs)} 件")
    _draw_generator_card(ed, objs[0])
    if grp is None:
        return
    key = ("grp", gid)
    # 位置：显示组锚点（脚本原点世界位置），增量平移（改多少挪多少）
    c = tuple(grp.pos)
    changed, v = imgui.input_float3("位置", *c, format="%.2f")
    if changed:
        _grp_before(ed, gid)
        ed.group_move(gid, (v[0] - c[0], v[1] - c[1], v[2] - c[2]))
    if imgui.is_item_deactivated_after_edit():
        ed.commit_group_edit(key)
    # 姿态（欧拉度，与单件面板同款约定）：增量旋转绕组锚点，组朝向同步
    q = glm.quat(*grp.toward)
    e = glm.degrees(glm.eulerAngles(q))            # (pitch, yaw, roll)
    changed, ev = imgui.input_float3("姿态°", *e)
    if changed:
        _grp_before(ed, gid)
        qn = glm.quat(glm.radians(glm.vec3(*ev)))
        ed.group_rotate(gid, qn * glm.inverse(q))
    if imgui.is_item_deactivated_after_edit():
        ed.commit_group_edit(key)
    # 整体缩放：显示组累计因子（绝对值），按比值施加
    changed, sv = imgui.input_float("整体缩放", grp.scale, step=0.1)
    if changed and sv > 0.05:
        _grp_before(ed, gid)
        ed.group_scale(gid, sv / grp.scale)
    if imgui.is_item_deactivated_after_edit():
        ed.commit_group_edit(key)
    if imgui.button("删除所选", u(120), u(28)):
        ed.delete_selected()
    if imgui.button("复制所选", u(120), u(28)):
        ed.copy_selected()


def _draw_single_obj(ed, o):
    from project_store import ModelObj, CheckpointObj, ReferenceObj
    if isinstance(o, ModelObj):
        imgui.text(f"障碍模型：{o.type}")
    elif isinstance(o, CheckpointObj):
        imgui.text(f"检查点：{o.type}")
    else:
        imgui.text(f"参考图：{o.file}")
    # 数值编辑撤销（三控件共用一份会话快照）：首帧 changed 记快照到
    # ed.panel_before，widget 失焦（is_item_deactivated_after_edit）时入栈
    # ——changed 与 deactivated 不同帧，不可同帧判与。
    # 生成器组成员（单成员组才可达此面板）：变换改走组辅助，组元数据
    # （pos/toward/scale）全程同步（编辑重生成保留变换），撤销用工程
    # 快照会话（覆盖组元数据）而非 snap3 三槽
    gid = getattr(o, "gid", None)
    key = ("gobj", o.uid) if gid is not None else ("obj", o.uid)

    def _begin():
        if key not in ed.panel_before:
            ed.panel_before[key] = project_state(ed.proj)

    def _end():
        state = ed.panel_before.pop(key, None)
        if state is not None:
            ed.undo.push("改组参数", state, project_state(ed.proj))

    changed, v = imgui.input_float3("位置", *o.pos, format="%.2f")
    if changed:
        if gid is None:
            ed.panel_before.setdefault(key, snap3(o))
            o.pos = tuple(v)
            ed.apply_transform(o)
        else:
            _begin()
            ed.group_move(gid, (v[0] - o.pos[0], v[1] - o.pos[1],
                               v[2] - o.pos[2]))
    if imgui.is_item_deactivated_after_edit():
        if gid is None:
            snap = ed.panel_before.pop(key, None)
            if snap is not None:
                ed.commit_obj_transform(o, snap)
        else:
            _end()
    # 姿态（欧拉度）：参考图无 toward（贴地，朝向走下方 yaw 控件），跳过
    # （简报裸 glm.quat(*o.toward) 对参考图 AttributeError——实现修正）
    if not isinstance(o, ReferenceObj):
        q = glm.quat(*o.toward)
        e = glm.degrees(glm.eulerAngles(q))       # (pitch, yaw, roll)
        changed, ev = imgui.input_float3("姿态°", *e)
        if changed:
            qn = glm.quat(glm.radians(glm.vec3(*ev)))
            if gid is None:
                ed.panel_before.setdefault(key, snap3(o))
                o.toward = (qn.w, qn.x, qn.y, qn.z)
                ed.apply_transform(o)
            else:
                # 增量旋转＝组旋转：成员朝向落到 qn、组朝向同步
                _begin()
                ed.group_rotate(gid, qn * glm.inverse(q))
        if imgui.is_item_deactivated_after_edit():
            if gid is None:
                snap = ed.panel_before.pop(key, None)
                if snap is not None:
                    ed.commit_obj_transform(o, snap)
            else:
                _end()
    # 姿态° 与尺寸/缩放：input_float3 无 step 形参（pyimgui 2.0 实测
    # TypeError）——简报的 step=1.0/step=0.1 为无效关键字，实现裁定删去
    n = 2 if isinstance(o, CheckpointObj) else 3
    if isinstance(o, ReferenceObj):
        changed, yaw = imgui.input_float("朝向°", o.yaw, step=1.0)
        if changed:
            # 与其他控件同款撤销：快照 yaw 在 toward 槽（snap3 约定）
            ed.panel_before.setdefault(key, snap3(o))
            o.yaw = yaw
        if imgui.is_item_deactivated_after_edit():
            snap = ed.panel_before.pop(key, None)
            if snap is not None:
                ed.commit_obj_transform(o, snap)
    elif gid is not None:
        # 生成器组成员：单轴缩放无效——只提供整体等比缩放（组累计因子）
        grp = ed._group(gid)
        if grp is not None:
            changed, sv = imgui.input_float("整体缩放", grp.scale, step=0.1)
            if changed and sv > 0.05:
                _begin()
                ed.group_scale(gid, sv / grp.scale)
            if imgui.is_item_deactivated_after_edit():
                _end()
    else:
        changed, sv = imgui.input_float3("尺寸" if n == 3 else "缩放",
                                         *(o.size + (1.0,) * (3 - n))[:3],
                                         format="%.2f")
        if changed:
            ed.panel_before.setdefault(key, snap3(o))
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
            # 颜色编辑撤销（终审 I-2）：首帧 changed 深拷贝记 texture 快照
            # （panel_before 范式，与数值编辑同款），失焦时 commit_texture
            ed.panel_before.setdefault(("tex", o.uid),
                                       copy.deepcopy(o.texture))
            o.texture[opt] = list(c)
        # 材质替换发生在模型打开层，需重开（不带 changed——失焦即重开）
        if imgui.is_item_deactivated_after_edit():
            snap = ed.panel_before.pop(("tex", o.uid), None)
            if snap is not None:
                ed.commit_texture(o, snap)
            ed.rebuild_textures(o)
        if imgui.button("用图片…", u(88), u(24)):
            ed.open_file_dialog("texture", {"uid": o.uid, "opt": opt})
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
    if imgui.button("编辑参数并重新生成…", u(180), u(28)):
        # 与新建同款左下角实时调参浮窗（用户裁定，替代中间大弹窗）
        err = ed.start_gen_op_edit(g.gid)
        if err:
            ed.dialog = ("error", {"msg": err})


def draw_object_bar(ed):
    """右侧物件栏（spec §6）：生成器/基础模型/检查点三分区。"""
    io = imgui.get_io()
    imgui.set_next_window_position(io.display_size.x - u(260),
                                   getattr(ed, "_menu_h", u(24)) + u(38))
    imgui.set_next_window_size(u(260), io.display_size.y - u(52))
    imgui.begin("物件栏", flags=imgui.WINDOW_NO_MOVE | imgui.WINDOW_NO_RESIZE)
    # 两个 pyimgui 2.0 陷阱（实测返回形态）：
    # 1) 旗标必须关键字传——collapsing_header 位置第 2 形参是 visible，
    #    按位传 TREE_NODE_DEFAULT_OPEN 会被当成 visible；
    # 2) 返回值恒为 (expanded, visible) 二元组（flags-only 时 (e, None)），
    #    裸 if 对 (False, None) 恒真——必须取 [0] 判展开，否则折叠失效
    if imgui.collapsing_header("生成器",
                               flags=imgui.TREE_NODE_DEFAULT_OPEN)[0]:
        for g in ed.asset_gens:
            if imgui.selectable(g.name, ed.place == ("gen", g.id))[0]:
                # Blender 式使用流程（用户裁定）：点生成器→进放置模式→
                # 视口点落点→左下角浮窗实时调参（先收口进行中的会话）
                ed.close_gen_op()
                ed.place = ("gen", g.id)
    if imgui.collapsing_header("基础模型",
                               flags=imgui.TREE_NODE_DEFAULT_OPEN)[0]:
        for bd in sorted(ed.barrier_defs.values(), key=lambda b: b.name):
            if imgui.selectable(bd.name, ed.place == ("model", bd.id))[0]:
                ed.place = ("model", bd.id)
    if imgui.collapsing_header("检查点",
                               flags=imgui.TREE_NODE_DEFAULT_OPEN)[0]:
        for cd in sorted(ed.cp_defs.values(), key=lambda c: c.name):
            if imgui.selectable(cd.name, ed.place == ("checkpoint", cd.id))[0]:
                ed.place = ("checkpoint", cd.id)
    # 无效资产：禁用态提示（spec §8——不可选但可见）
    for name in ed.invalid_barrier_names:
        imgui.text_disabled(f"[损坏] {name}")
    for name in ed.invalid_cp_names:
        imgui.text_disabled(f"[损坏] {name}")
    for name in ed.invalid_gen_ids:
        imgui.text_disabled(f"[损坏] {name}")
    imgui.end()


def _draw_gen_params(gd, values):
    """按 ParamDef schema 绘制参数控件（就地改 values），返回本轮是否有
    改动。生成器左下角实时调参浮窗（新建与编辑既有组共用）调用。控件
    全集：int/float=数字输入、bool=勾选框、enum=下拉、color=色板、
    text=文本框、file=文本框+浏览按钮（系统文件窗，任意类型不过滤）。"""
    changed_any = False
    for p in gd.params:
        if p.type in ("int", "float"):
            step = p.step or (1 if p.type == "int" else 0.1)
            changed, v = imgui.input_float(p.label, values[p.key], step=step)
            if changed:
                changed_any = True
                v = round(v) if p.type == "int" else v
                if p.min is not None:
                    v = max(p.min, v)
                if p.max is not None:
                    v = min(p.max, v)
                values[p.key] = v
        elif p.type == "bool":
            changed, v = imgui.checkbox(p.label, values[p.key])
            if changed:
                changed_any = True
                values[p.key] = v
        elif p.type == "color":
            changed, c = imgui.color_edit3(p.label, *values[p.key])
            if changed:
                changed_any = True
                values[p.key] = list(c)
        elif p.type in ("text", "file"):
            changed, s = imgui.input_text(p.label, str(values[p.key]), 256)
            if changed:
                changed_any = True
                values[p.key] = s
            if p.type == "file":
                imgui.same_line()
                if imgui.button("浏览…", u(56), u(24)):
                    # 阻塞式系统文件窗（zenity/tk）；取消不改动，系统窗
                    # 不可用时用户仍可手输路径
                    path = system_open_dialog("选择文件")
                    if path:
                        values[p.key] = path
                        changed_any = True
        else:                                  # enum
            cur = values[p.key]
            # 预览文本显示名称而非原始值；值不在 options（旧档）回退原值
            shown = next((lb for v, lb in p.options if v == cur), str(cur))
            if imgui.begin_combo(p.label, shown):
                for val, label in p.options:
                    if imgui.selectable(label, val == cur)[0]:
                        values[p.key] = val
                        changed_any = True
                imgui.end_combo()
    return changed_any


def draw_gen_op_panel(ed):
    """左下角生成器实时调参浮窗（Blender 式，用户裁定）：物件栏点生成器
    →视口点落点后出现；参数改动即时重生成（regen_gen_op，实时可览），
    「完成」按钮或任何新的编辑操作（各入口 close_gen_op）自动关闭。"""
    op = getattr(ed, "gen_op", None)
    if op is None:
        return
    io = imgui.get_io()
    gd = op["gen"]
    # 高度按参数数量自适应（上限半屏，超出出滚动条）
    h = min(u(110 + 36 * len(gd.params)), io.display_size.y * 0.5)
    # 横向让开左列面板（检查点/选中物体，宽 u(300) 落 x=0）：浮窗贴其
    # 右侧、仍沉到屏幕底部——只覆盖 3D 视图，不叠任何已有窗口（用户裁定）
    imgui.set_next_window_position(u(308), io.display_size.y - h - u(8))
    imgui.set_next_window_size(u(284), h)
    imgui.begin("生成器调参##genop",
                flags=imgui.WINDOW_NO_MOVE | imgui.WINDOW_NO_RESIZE
                | imgui.WINDOW_NO_COLLAPSE)
    if op.get("gmeta") is not None:         # 编辑既有组/手柄新建：不显示落点
        if op.get("handle"):                # 创建手柄启动的新会话
            imgui.text(f"{gd.name}（手柄新建）")
        else:
            imgui.text(f"{gd.name}（编辑组）")
    else:
        ax, _, az = op["anchor"]
        imgui.text(f"{gd.name}（落点 {ax:.1f}, {az:.1f}）")
    imgui.separator()
    if _draw_gen_params(gd, op["values"]):
        ed.regen_gen_op()         # 实时重生成（失败见下方红字，保留上一版）
    if op["err"]:
        imgui.push_style_color(imgui.COLOR_TEXT, 1.0, 0.45, 0.45, 1.0)
        imgui.text(op["err"])
        imgui.pop_style_color(1)
    if imgui.button("完成", u(100), u(28)):
        ed.close_gen_op()
    imgui.end()


def draw_cp_markers(ed):
    """检查点序号/箭头：投影中心 → imgui 背景层（spec §5）。"""
    dl = imgui.get_background_draw_list()
    for i, c in enumerate(ed.proj.checkpoints):
        cd = ed.cp_defs.get(c.type)
        shape = cd.shape if cd else [(-1, -1), (1, -1), (1, 1), (-1, 1)]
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
                0.2, 0.9, 0.9, 0.9), num_segments=24, thickness=u(1.5))
            dl.add_text(x - u(5), y - u(9), imgui.get_color_u32_rgba(
                1, 1, 1, 0.95), str(i + 1))
        else:                              # arrow：门法线方向屏幕箭头
            fwd = qq * glm.vec3(0, 0, 1)
            tip = ed.project_point((ctr.x + fwd.x, ctr.y + fwd.y,
                                    ctr.z + fwd.z))
            if tip is not None:
                ang = math.atan2(tip[1] - y, tip[0] - x)
                col = imgui.get_color_u32_rgba(0.2, 0.9, 0.9, 0.9)
                # 主线：中心 → 尖端；倒刺从**尖端**往回画（曾误从中心画
                # 成尾部燕尾——箭头方向看着反了）
                tipx = x + math.cos(ang) * u(16)
                tipy = y + math.sin(ang) * u(16)
                dl.add_line(x, y, tipx, tipy, col, u(2))
                for off in (2.6, -2.6):
                    dl.add_line(tipx, tipy,
                                tipx + math.cos(ang + off) * u(9),
                                tipy + math.sin(ang + off) * u(9),
                                col, u(2))


def _draw_box_rect(ed):
    x0, y0, x1, y1 = ed.box_drag_rect
    dl = imgui.get_background_draw_list()
    col = imgui.get_color_u32_rgba(0.3, 0.8, 1.0, 0.6)
    dl.add_rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1),
                col, thickness=u(1))


class FileDialog:
    """简易文件选择器（spec §6）：目录浏览 + 图片过滤（参考图/贴图共用）。"""

    IMG_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".webp")

    def __init__(self, payload):
        import pathlib
        self.payload = payload           # {"purpose": "reference"/"texture", ...}
        self.dir = pathlib.Path.home()
        self.picked = None               # 已点选的图片（确定前可再换）

    def draw(self, ed) -> "str | None":
        """每帧绘制；返回确认的绝对路径（未确认/取消返回 None）。
        自管理生命周期：取消时把 ed.dialog 复位（弹窗随实例消亡自动收起）。"""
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
        except OSError:                  # 目录不可读（权限/挂载失效）容错
            entries = []
        shown = 0
        for p in entries:
            if shown >= 400:             # 超大目录截断防卡
                break
            if p.is_dir():
                shown += 1               # 目录也计入截断额度（简报仅在点入时
                if imgui.selectable(f"[目录] {p.name}")[0]:   # 计数，与文件
                    self.dir = p         # 分支不对称——实现裁定统一）
            elif p.suffix.lower() in self.IMG_EXT:
                shown += 1
                if imgui.selectable(p.name)[0]:
                    self.picked = p
        if imgui.button("上级", u(80), u(28)):
            self.dir = self.dir.parent
        imgui.same_line()
        # 短路：未选图片时不绘制「确定」（不存在可确认的对象）
        ok = bool(self.picked) and imgui.button("确定", u(80), u(28))
        imgui.same_line()
        if imgui.button("取消", u(80), u(28)):
            imgui.end_popup()
            ed.dialog = None
            return None
        imgui.end_popup()
        return str(self.picked) if ok else None


def draw_file_dialog(ed):
    """文件选择器接线：ed.filedlg 常驻实例（dialog 为 ("file",...) 时创建）。
    确认后按 payload.purpose 分派：reference→加参考图；texture→贴图替换。"""
    if isinstance(ed.dialog, tuple) and ed.dialog[0] == "file":
        if not isinstance(getattr(ed, "filedlg", None), FileDialog):
            ed.filedlg = FileDialog(ed.dialog[1])
        picked = ed.filedlg.draw(ed)
        if picked is not None:
            payload = ed.dialog[1]
            ed.dialog = None
            ed.filedlg = None
            ed._dispatch_file_pick(payload.get("purpose", "reference"),
                                   payload, picked)


def draw_popups(ed):
    """弹窗分派：save_as / export / quit_confirm / error（spec §6）。
    ed.dialog=(kind, payload)；文本输入状态存 payload。"""
    # 会话切换清理：离开一个弹窗会话（dialog 关闭或 kind 变化）时清旧
    # 残留 filedlg（FileDialog 实例，含 picked 点选残留）；从 None 新开
    # 不清（当帧其他绘制函数刚初始化的会话不能拆）
    prev = getattr(ed, "_dialog_prev", None)
    if prev is not None:
        prev_kind = prev[0] if isinstance(prev, tuple) else None
        cur_kind = ed.dialog[0] if isinstance(ed.dialog, tuple) else None
        if cur_kind != prev_kind:
            ed.filedlg = None
    ed._dialog_prev = ed.dialog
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
            name = _input("name", "名称", payload.get("name", ed.proj.name))
            if imgui.button("确定", u(100), u(30)):
                # 标识自动生成（用户裁定）：不再手填——从名称派生（非法/
                # 空白字符换下划线，非 ASCII 取文本哈希），恒过白名单
                # （export_track 不校验 track_id，手填 "../" 会越出 track/
                # 落盘——自动生成即天然安全）。另存为须避开现存工程目录
                # （冲突自动加后缀）；导出同名覆盖（导出即最新语义）
                pid = auto_pid(name,
                               unique_root="project" if kind == "save_as"
                               else None)
                err = (ed.save_as(pid, name) if kind == "save_as"
                       else ed.export(pid))
                ed.dialog = ("error", {"msg": err}) if err else None
            imgui.same_line()
            if imgui.button("取消", u(100), u(30)):
                ed.dialog = None
            if "error" in payload:
                imgui.text(payload["error"])
            imgui.end_popup()
    elif kind == "export_pak":
        title = ("另存为工程(外部)" if payload.get("mode") == "project"
                 else "导出为赛道(外部)")
        imgui.open_popup(title)
        if imgui.begin_popup_modal(title,
                                   flags=imgui.WINDOW_ALWAYS_AUTO_RESIZE)[0]:
            # 参数一：文件名（完整路径）+ 浏览（系统保存窗，spec 第 5 节）。
            # 布局（用户裁定）：标签在输入框左侧「文件名: [    ] [浏览]」，
            # 故标签用独立 text + 输入框用 ## 隐藏标签
            imgui.text("文件名:")
            imgui.same_line()
            changed, nv = imgui.input_text(
                "##pak_path", payload.setdefault("path", ""), 300)
            if changed:
                payload["path"] = nv
            imgui.same_line()
            if imgui.button("浏览…", u(80), u(24)):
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
    elif kind == "quit_confirm":
        # exit_app：关窗（X/Alt+F4）入口 → 退出程序；False：应用内退出
        # 按钮 → 回主菜单
        exit_app = payload.get("exit_app", False)
        imgui.open_popup("未保存的改动")
        if imgui.begin_popup_modal("未保存的改动",
                                   flags=imgui.WINDOW_ALWAYS_AUTO_RESIZE)[0]:
            imgui.text("工程有未保存的改动。")
            if imgui.button("保存并退出", u(120), u(30)):
                ed._do_quit(save_first=True, exit_app=exit_app)
            imgui.same_line()
            if imgui.button("不保存退出", u(120), u(30)):
                if exit_app:
                    ed._do_quit(exit_app=True)
                else:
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
