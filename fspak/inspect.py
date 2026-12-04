"""fspak 校验：zip → InstallPlan（spec 2026-12-04 第 2 节）。
纯逻辑：只读 zip 与 data_root 的存在性，零落盘、零 UI。"""
import os
import stat
import zipfile
from dataclasses import dataclass, field

# 唯一允许写入的数据根子目录（fspak-export spec 第 2 节白名单，含 project）
WHITELIST_ROOTS = ("scene", "shader_packs", "track", "barrier", "project")

# 解压总大小（未压缩累计）上限，防 zip 炸弹（spec 第 2 节）
MAX_TOTAL_BYTES = 2 * 1024 ** 3

# 程序文件扩展名（spec 第 2 节表）：Python / 着色器 / 脚本可执行，
# 命中即触发安装屏的来源可信确认
PROGRAM_EXTS = {
    ".py", ".pyw", ".pyc",
    ".glsl", ".vert", ".frag", ".shader", ".comp", ".geo", ".tesc", ".tesl",
    ".sh", ".bat", ".cmd", ".ps1", ".exe", ".dll", ".so", ".dylib",
}


@dataclass
class InstallPlan:
    """校验产物：entries 按路径排序；invalid 时 error 记整包拒绝原因。"""
    valid: bool = True
    error: str = ""
    name: str = ""                    # 展示名（排序后首条目前两段）
    entries: list = field(default_factory=list)        # 全部条目（含目录）
    program_files: list = field(default_factory=list)  # 程序文件相对路径
    overwrites: list = field(default_factory=list)     # 数据根已存在将被覆盖的文件


def _entry_ok(name: str) -> bool:
    """条目路径安全：非绝对、无盘符、无反斜杠、无空段/..、在白名单根下。"""
    if name.startswith("/") or "\\" in name:
        return False
    head = name.split("/")[0]
    if ":" in head:  # Windows 盘符（C:/…）
        return False
    parts = name.split("/")
    if any(p in ("", "..") for p in parts):
        return False
    return parts[0] in WHITELIST_ROOTS


def inspect_pak(zip_path: str, data_root: str = ".") -> InstallPlan:
    """读取 fspak 并生成安装计划；任何整包拒绝条件命中即 valid=False。"""
    plan = InstallPlan()
    try:
        zf = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile) as e:
        plan.valid = False
        plan.error = f"无法读取扩展包：{e}"
        return plan
    total = 0
    with zf:
        for info in sorted(zf.infolist(), key=lambda i: i.filename):
            is_dir = info.filename.endswith("/")
            entry = info.filename.rstrip("/")
            if not entry or not _entry_ok(entry):
                plan.valid = False
                plan.error = f"包内路径越界（禁止写入白名单外/逃逸路径）：{info.filename}"
                return plan
            # 符号链接条目拒绝（spec 第 2 节；高 16 位 = unix st_mode）
            if (info.external_attr >> 16) & 0o170000 == stat.S_IFLNK:
                plan.valid = False
                plan.error = f"包内含符号链接条目，拒绝：{info.filename}"
                return plan
            total += info.file_size
            if total > MAX_TOTAL_BYTES:
                plan.valid = False
                plan.error = "解压总大小超过 2GB 上限，拒绝"
                return plan
            plan.entries.append(entry)
            if is_dir:
                continue
            ext = os.path.splitext(entry)[1].lower()
            if ext in PROGRAM_EXTS:
                plan.program_files.append(entry)
            if os.path.exists(os.path.join(data_root, entry)):
                plan.overwrites.append(entry)
    if not plan.entries:
        plan.valid = False
        plan.error = "包是空的"
        return plan
    first = plan.entries[0].split("/")
    plan.name = "/".join(first[:2]) if len(first) >= 2 else first[0]
    return plan
