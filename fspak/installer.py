"""fspak 安装：InstallPlan → 数据根落盘（spec 第 3 节）。
逐条目覆盖写（临时名 + 原子改名）；任一失败即停不回滚（半装状态提示重装）。"""
import os
import zipfile

from .inspect import WHITELIST_ROOTS


def _target_ok(dest: str) -> bool:
    """落盘目标白名单复检（纵深防御，防 TOCTOU 式构造，spec 第 3 节）。
    与 inspect._entry_ok 对齐：首段在白名单即可，裸白名单根目录条目
    （标准 zip -r 必产的 scene/ 之类）放行；.. 段与绝对路径仍拒绝。"""
    parts = os.path.normpath(dest).split(os.sep)
    return (parts[0] in WHITELIST_ROOTS
            and ".." not in parts and not os.path.isabs(dest))


def install_pak(plan, zip_path: str, data_root: str = ".") -> tuple:
    """按计划解压。返回 (成功?, 消息)；plan 非法直接拒绝。"""
    if not plan.valid:
        return False, f"安装计划非法：{plan.error}"
    try:
        zf = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile) as e:
        return False, f"无法读取扩展包：{e}"
    done = 0
    with zf:
        try:
            for info in sorted(zf.infolist(), key=lambda i: i.filename):
                rel = info.filename.rstrip("/")
                if not rel:
                    continue  # zip 根的空条目
                dest = os.path.join(data_root, rel)
                # 复检包内相对路径（rel）：data_root 是可信落根本身，不参与白名单判断；
                # 若传拼接后的 dest，绝对 data_root 下 parts[0] 恒为空段，复检必假阳性
                if not _target_ok(rel):
                    return False, f"目标路径越界（白名单复检失败）：{rel}"
                if info.filename.endswith("/"):
                    os.makedirs(dest, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                tmp = dest + ".fspak_tmp"
                with zf.open(info) as src, open(tmp, "wb") as out:
                    out.write(src.read())
                os.replace(tmp, dest)  # 原子改名，覆盖旧文件
                done += 1
        except OSError as e:
            # 任一条目落盘失败即停不回滚（半装提示重装），按契约回报已完成数与原因
            return False, f"已安装 {done} 个文件后失败：{e}"
    return True, f"已安装 {done} 个文件"
