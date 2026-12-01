"""工程选择页（3.2 赛道编辑器入口）：列表 + 新建/编辑/复制/删除。"""
import imgui
from ui_scale import u
from .base import Screen
from project_store import (_PID_RE, copy_project, create_project,
                           delete_project, list_projects)


class EditorSelectScreen(Screen):
    def enter(self, app):
        self.app = app
        self.projects = list_projects()
        self.selected = None            # pid
        self.dialog = None              # ("new", {...}) / ("copy", {...}) / ("del", {...})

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
        # 自适应布局（修重叠）：按钮列贴右缘固定宽，列表自适应占余宽——
        # 窄窗下列表收窄而非与按钮列重叠（原 0.08w+640 固定宽 vs 0.55w
        # 按钮列，窗口 <~1360px 即开始重叠且随变窄加深）
        btn_w = u(200)
        col_x = w - btn_w - u(24)               # 按钮列固定贴右
        list_x = u(40)
        list_w = max(u(240), col_x - u(24) - list_x)   # 列表铺满余宽
        imgui.set_cursor_pos((list_x, h * 0.24))
        imgui.begin_child("##list", list_w, h * 0.62, border=True)
        for info in self.projects:
            label = (f"{info.name}  ({info.pid})"
                     + ("" if info.valid else f"  [损坏: {info.error}]"))
            # invalid 标红不可选（控制器裁定）：文本染红提示 + 选中门控
            # info.valid（简报的 and info.valid 分支）；push/pop 按进 selectable
            # 前捕获的同一条件配对，帧内不会失衡
            if not info.valid:
                imgui.push_style_color(imgui.COLOR_TEXT, 0.95, 0.35, 0.35, 1)
            if imgui.selectable(label, self.selected == info.pid)[0] \
                    and info.valid:
                self.selected = info.pid
            if not info.valid:
                imgui.pop_style_color(1)
        imgui.end_child()
        imgui.set_cursor_pos((col_x, h * 0.24))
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
                # 标识净化（安全，控制器裁定）：进 store 前先白名单校验，
                # 不过则弹窗内报错不关闭（复用简报的 error 显示分支）
                if not _PID_RE.match(p["pid"] or ""):
                    p["error"] = (f"非法工程标识: {p['pid']!r}"
                                  "（仅字母数字_-，≤64 字符）")
                else:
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
