"""扩展包安装屏：双击 .fspak 启动后的首屏（spec 第 4 节）。
状态机抽成 PakInstallController 纯类（可测），Screen 只做渲染与事件接线。"""
import imgui
import pygame

from .base import Screen
from fspak.inspect import inspect_pak
from fspak.installer import install_pak
from ui_scale import u


class PakInstallController:
    """confirm（确认页）→ done（完成）/ error（整包拒绝或安装失败）。"""

    def __init__(self, plan):
        self.plan = plan
        self.trusted = False     # 「我已确认来源可信」勾选（仅程序文件包需要）
        self.state = "confirm" if plan.valid else "error"
        self.message = plan.error  # error 态展示原因；done 态展示安装结果

    def can_install(self) -> bool:
        return (self.state == "confirm"
                and (not self.plan.program_files or self.trusted))

    def confirm_install(self, zip_path: str, data_root: str = ".") -> None:
        if not self.can_install():
            return
        ok, msg = install_pak(self.plan, zip_path, data_root)
        self.message = msg
        self.state = "done" if ok else "error"


class PakInstallScreen(Screen):
    def __init__(self, pak_path: str):
        self.pak_path = pak_path

    def enter(self, app):
        self.app = app
        self.ctrl = PakInstallController(inspect_pak(self.pak_path))

    def handle_event(self, event):
        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            self._to_main_menu()

    def _to_main_menu(self):
        from .main_menu import MainMenuScreen
        self.app.switch(MainMenuScreen())

    def render_ui(self):
        imgui.set_next_window_position(0, 0)
        io = imgui.get_io()
        imgui.set_next_window_size(io.display_size[0], io.display_size[1])
        imgui.begin("##pak_install",
                    flags=imgui.WINDOW_NO_TITLE_BAR | imgui.WINDOW_NO_MOVE)
        imgui.text("安装扩展包")
        imgui.separator()
        if self.ctrl.state == "error":
            imgui.text(f"无法安装：{self.ctrl.message}")
            if imgui.button("返回主菜单", u(200), u(40)):
                self._to_main_menu()
        elif self.ctrl.state == "done":
            imgui.text(f"安装完成：{self.ctrl.message}")
            imgui.text(f"包：{self.ctrl.plan.name}")
            if imgui.button("返回主菜单", u(200), u(40)):
                self._to_main_menu()
        else:  # confirm
            p = self.ctrl.plan
            # 默认只显示提示摘要与敏感（程序文件）警告；明细折叠展开查看
            # （用户裁定 2026-12-04）。collapsing_header 返回 (expanded,
            # visible) 二元组，必须取 [0] 判展开（editor_ui 物件栏同坑）
            imgui.text(f"包：{p.name}")
            imgui.text(f"共 {len(p.entries)} 个条目"
                       f"（将覆盖 {len(p.overwrites)} 个已有文件）")
            if p.overwrites:
                if imgui.collapsing_header(
                        f"将覆盖的文件（{len(p.overwrites)}）")[0]:
                    for entry in p.overwrites:
                        imgui.bullet_text(entry)
            if p.program_files:
                imgui.push_style_color(imgui.COLOR_TEXT, 1.0, 0.6, 0.3, 1.0)
                imgui.text(f"警告：该包包含 {len(p.program_files)} 个程序文件"
                           "（安装即执行第三方代码，请确认来源可信后再继续！）")
                imgui.pop_style_color(1)
                if imgui.collapsing_header(
                        f"程序文件清单（{len(p.program_files)}）")[0]:
                    for f in p.program_files:
                        imgui.bullet_text(f)
                _, self.ctrl.trusted = imgui.checkbox("我已确认来源可信",
                                                      self.ctrl.trusted)
            # 安装按钮：不可用时置灰（程序文件未勾选信任）
            if imgui.button("安装", u(200), u(40)) and self.ctrl.can_install():
                self.ctrl.confirm_install(self.pak_path)
            imgui.same_line()
            if imgui.button("取消安装", u(200), u(40)):
                self._to_main_menu()
        imgui.end()
