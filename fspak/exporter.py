"""fspak 打包器：条目清单 → .fspak（spec 2026-12-04-fspak-export 第 3 节）。
纯通用——不知道工程结构；arcname 白名单校验防调用方拼出非法包。"""
import os
import zipfile

from .inspect import WHITELIST_ROOTS


def _arcname_ok(arcname: str) -> bool:
    """包内相对路径校验：正斜杠、无 ..//绝对/盘符/空段、首段在白名单。"""
    if "\\" in arcname or arcname.startswith("/"):
        return False
    if ":" in arcname.split("/")[0]:       # Windows 盘符（C:/…）
        return False
    parts = arcname.split("/")
    if any(p in ("", "..") for p in parts):
        return False
    return parts[0] in WHITELIST_ROOTS


def write_pak(dest_path: str, entries) -> None:
    """entries=[(绝对源路径, 包内相对路径)] → 压缩写 dest_path。
    先校验全部 arcname（违规抛 ValueError，零落盘）；写 .fspak_tmp 后
    os.replace 原子改名——目标已存在即覆盖（导出即最新）。失败清理 tmp。"""
    for _src, arc in entries:
        if not _arcname_ok(arc):
            raise ValueError(f"包内路径不在白名单目录内: {arc}")
    tmp = dest_path + ".fspak_tmp"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            for src, arc in entries:
                zf.write(src, arc)
        os.replace(tmp, dest_path)
    except BaseException:
        # 半写 tmp 不留残骸（键盘中断/异常统一清理后重抛）
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
