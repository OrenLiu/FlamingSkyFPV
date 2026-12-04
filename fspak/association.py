"""系统文件关联绑定/解绑（spec 第 5 节）。
Linux = XDG 三件套（mime xml + .desktop + mimeapps.list 默认应用）；
Windows = HKCU 注册表（winreg，平台门控导入）。
入口三个：association_status / bind_fspak_association / unbind_fspak_association。"""
import os
import subprocess
import sys
from pathlib import Path

try:
    import winreg  # 仅 Windows 存在；测试以 monkeypatch 假模块注入
except ImportError:
    winreg = None

MIME_TYPE = "application/x-flamingsky-fspak"
DESKTOP_APP_ID = "flamingsky-fpv-fspak"   # .desktop 文件基名
_PROGID = "FlamingSkyFPV.fspak"           # Windows ProgID
_EXT = "fspak"

_MIME_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="{MIME_TYPE}">
    <comment>FlamingSkyFPV 扩展包</comment>
    <glob pattern="*.fspak"/>
  </mime-type>
</mime-info>
"""


def default_launch_cmd() -> str:
    """绑定用启动命令：打包版 = exe；源码运行 = python + main.py 绝对路径。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{sys.executable}" "{main_py}"'


def _xdg_data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME")
                or os.path.expanduser("~/.local/share"))


def _xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"))


def _mime_xml_path() -> Path:
    return _xdg_data_home() / "mime" / "packages" / "x-flamingsky-fspak.xml"


def _desktop_path() -> Path:
    return _xdg_data_home() / "applications" / f"{DESKTOP_APP_ID}.desktop"


def _mimeapps_path() -> Path:
    return _xdg_config_home() / "mimeapps.list"


def _run_desktop_db_update(cmd):
    """刷新桌面数据库（工具不存在则静默跳过——文件本身已生效，spec 第 5 节）。
    独立成函数供测试打桩。"""
    try:
        subprocess.run(cmd, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        pass


def _set_mimeapps_default(path: Path) -> None:
    """mimeapps.list 的 [Default Applications] 段写入/替换本包默认行，
    保留其他段与其他条目。"""
    entry = f"{MIME_TYPE}={DESKTOP_APP_ID}.desktop"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    out, in_default, replaced = [], False, False
    for ln in lines:
        stripped = ln.strip()
        if stripped.startswith("["):
            if in_default and not replaced:
                out.append(entry)
                replaced = True
            in_default = stripped.lower() == "[default applications]"
            out.append(ln)
            continue
        if in_default and stripped.split("=")[0].strip() == MIME_TYPE:
            if not replaced:
                out.append(entry)
                replaced = True
            continue  # 旧的本包默认行丢弃
        out.append(ln)
    if in_default and not replaced:
        out.append(entry)
        replaced = True
    if not replaced:
        out += ["[Default Applications]", entry]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def _remove_mimeapps_default(path: Path) -> None:
    if not path.exists():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    out, in_default = [], False
    for ln in lines:
        stripped = ln.strip()
        if stripped.startswith("["):
            in_default = stripped.lower() == "[default applications]"
            out.append(ln)
            continue
        if in_default and stripped.split("=")[0].strip() == MIME_TYPE:
            continue
        out.append(ln)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def _bind_linux(launch_cmd: str) -> tuple:
    mime_xml = _mime_xml_path()
    mime_xml.parent.mkdir(parents=True, exist_ok=True)
    mime_xml.write_text(_MIME_XML, encoding="utf-8")
    desktop = _desktop_path()
    desktop.parent.mkdir(parents=True, exist_ok=True)
    desktop.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=FlamingSkyFPV 扩展包安装器\n"
        f"Exec={launch_cmd} %f\n"
        "NoDisplay=true\n"
        f"MimeType={MIME_TYPE};\n",
        encoding="utf-8")
    _set_mimeapps_default(_mimeapps_path())
    _run_desktop_db_update(("update-mime-database",
                            str(_xdg_data_home() / "mime")))
    _run_desktop_db_update(("update-desktop-database",
                            str(_xdg_data_home() / "applications")))
    return True, "已绑定 .fspak 双击打开（Linux/XDG）"


def _unbind_linux() -> tuple:
    _mime_xml_path().unlink(missing_ok=True)
    _desktop_path().unlink(missing_ok=True)
    _remove_mimeapps_default(_mimeapps_path())
    _run_desktop_db_update(("update-mime-database",
                            str(_xdg_data_home() / "mime")))
    _run_desktop_db_update(("update-desktop-database",
                            str(_xdg_data_home() / "applications")))
    return True, "已解绑 .fspak 文件关联"


def _status_linux() -> str:
    """绑定状态：.desktop 在且 mimeapps 默认行指向它 = bound。"""
    if not _desktop_path().is_file():
        return "unbound"
    p = _mimeapps_path()
    if not p.exists():
        return "unbound"
    in_default = False
    for ln in p.read_text(encoding="utf-8").splitlines():
        stripped = ln.strip()
        if stripped.startswith("["):
            in_default = stripped.lower() == "[default applications]"
            continue
        if in_default and stripped.startswith(f"{MIME_TYPE}="):
            return "bound"
    return "unbound"


def association_status() -> str:
    """'bound' | 'unbound' | 'unsupported'（macOS 运行时不可绑，spec 第 1 节）"""
    if sys.platform == "win32":
        return _status_windows()
    if sys.platform == "darwin":
        return "unsupported"
    return _status_linux()


def bind_fspak_association(launch_cmd=None) -> tuple:
    cmd = launch_cmd or default_launch_cmd()
    if sys.platform == "win32":
        return _bind_windows(cmd)
    if sys.platform == "darwin":
        return False, "macOS 需在 .app 构建期声明，暂不支持绑定"
    return _bind_linux(cmd)


def unbind_fspak_association() -> tuple:
    if sys.platform == "win32":
        return _unbind_windows()
    if sys.platform == "darwin":
        return False, "macOS 暂不支持解绑"
    return _unbind_linux()


# ---- Windows 分支（Task 4 实现；Linux 下不触发） ----

def _bind_windows(launch_cmd: str) -> tuple:
    """HKCU 注册表注册（spec 第 5 节）：.fspak 扩展键 → ProgID → open 命令。"""
    if winreg is None:
        return False, "winreg 不可用（非 Windows 平台）"
    ext_key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
                                 rf"Software\Classes\.{_EXT}")
    winreg.SetValueEx(ext_key, "", 0, winreg.REG_SZ, _PROGID)
    ext_key.Close()
    cls_key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
                                 rf"Software\Classes\{_PROGID}")
    winreg.SetValueEx(cls_key, "", 0, winreg.REG_SZ, "FlamingSkyFPV 扩展包")
    # 默认图标：打包版 exe 同目录 icon.ico（构建期放置）；缺失时静默略过
    icon = Path(sys.executable).with_name("icon.ico")
    if icon.is_file():
        winreg.SetValueEx(cls_key, "DefaultIcon", 0, winreg.REG_SZ, str(icon))
    cmd_key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
                                 rf"Software\Classes\{_PROGID}\shell\open\command")
    winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, f'{launch_cmd} "%1"')
    cmd_key.Close()
    cls_key.Close()
    return True, "已绑定 .fspak 双击打开（Windows 注册表）"


def _unbind_windows() -> tuple:
    if winreg is None:
        return False, "winreg 不可用（非 Windows 平台）"
    for sub in (rf"Software\Classes\.{_EXT}", rf"Software\Classes\{_PROGID}"):
        try:
            winreg.DeleteTree(winreg.HKEY_CURRENT_USER, sub)
        except OSError:
            pass  # 键不存在 = 已解绑，幂等
    return True, "已解绑 .fspak 文件关联"


def _status_windows() -> str:
    if winreg is None:
        return "unsupported"
    try:
        # 状态是只读查询：OpenKey 缺键抛 FileNotFoundError（⊂ OSError）绝不创建；
        # 此前用 CreateKeyEx 会在 HKCU 留空键（解绑后再查又复活一个），
        # 设置页曾每帧调用使其以帧率发生（最终审查 Finding 3）
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             rf"Software\Classes\.{_EXT}",
                             0, winreg.KEY_READ)
    except OSError:
        return "unbound"
    try:
        progid, _ = winreg.QueryValueEx(key, "")
    except OSError:
        return "unbound"
    finally:
        key.Close()
    return "bound" if progid == _PROGID else "unbound"
