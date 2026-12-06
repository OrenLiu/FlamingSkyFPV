# TTC 面选择：从 .ttc 字体集合中挑出简体中文字形面并重定位为独立 ttf。
#
# 根因（2026-12-02）：imgui(stb_truetype) 加载 .ttc 恒取第 0 面；Debian 的
# NotoSansCJK-*.ttc 第 0 面是 JP（日文字形标准），简体码位大多字形相同，但
# 少数汉字（直/真/骨/貌类）按日式写法渲染，观感像繁体/二简字。本模块解析
# ttcf 表头定位 SC 面偏移，把该面重定位成单字体文件，交给 pyimgui 的文件
# 加载 API（pyimgui 2.0 无内存/偏移入口，这是唯一干净路径）。
#
# 约束：纯标准库；任何解析失败一律静默回落（第 0 面降级渲染优于崩溃）。
import os
import struct
import tempfile

# SC 面识别标记：命中其一即认定为简体中文字形面
_SC_MARKS = ("CJK SC", "PingFang SC", "Simplified Chinese", "微软雅黑", "简体")

# 进程内缓存：(源路径, mtime_ns, size) -> 提取产物路径（磁盘缓存之上再挡一层）
_MEMO = {}


def _face_names(data: bytes, face_off: int) -> list:
    # 解析 face_off 处字面的 name 表，返回全部名称字符串（容错解码）。
    # TTC 内各面的表偏移以文件起点为绝对基准（面间可共享表）。
    if face_off + 12 > len(data):
        return []
    num_tables = struct.unpack_from(">H", data, face_off + 4)[0]
    name_off = name_len = None
    for i in range(num_tables):
        rec = face_off + 12 + 16 * i
        if rec + 16 > len(data):
            return []
        if data[rec:rec + 4] == b"name":
            name_off, name_len = struct.unpack_from(">II", data, rec + 8)
            break
    if not name_off or name_off + name_len > len(data):
        return []
    fmt, count, str_off = struct.unpack_from(">HHH", data, name_off)
    names = []
    for i in range(count):
        rec = name_off + 6 + 12 * i
        if rec + 12 > len(data):
            break
        plat, _enc, _lang, _nid, length, off = struct.unpack_from(">6H", data, rec)
        start = name_off + str_off + off
        if start < 0 or start + length > len(data):
            continue
        raw = data[start:start + length]
        if plat == 3:  # Windows 平台：UTF-16BE
            try:
                names.append(raw.decode("utf-16-be"))
            except UnicodeDecodeError:
                continue
        else:
            try:
                names.append(raw.decode("mac-roman"))
            except UnicodeDecodeError:
                continue
    return names


def select_sc_face(data: bytes):
    # 返回 SC 面的文件内绝对偏移；非 ttc / 无 SC 标记 / 数据异常返回 None。
    # 同分时优先文件序靠前者；Mono 面（等宽）劣后（正文场景不用等宽）。
    if len(data) < 16 or data[:4] != b"ttcf":
        return None
    try:
        num_fonts = struct.unpack_from(">I", data, 8)[0]
        best = None  # (偏移, 分数)
        for i in range(num_fonts):
            off = struct.unpack_from(">I", data, 12 + 4 * i)[0]
            joined = " ".join(_face_names(data, off))
            if any(m in joined for m in _SC_MARKS):
                score = 1 if "Mono" in joined else 0
                if best is None or score < best[1]:
                    best = (off, score)
        return best[0] if best else None
    except struct.error:
        return None


def extract_face(data: bytes, face_off: int) -> bytes:
    # 把 face_off 处字面重定位为独立 ttf：表数据顺次复制、目录偏移改写为
    # 新文件相对值。stb_truetype/Pillow 不校验 checksum，原值照抄即可。
    sfnt_ver = struct.unpack_from(">I", data, face_off)[0]
    num_tables, sr, es, rs = struct.unpack_from(">4H", data, face_off + 4)
    tables = []
    for i in range(num_tables):
        rec = face_off + 12 + 16 * i
        tag = data[rec:rec + 4]
        csum, off, length = struct.unpack_from(">III", data, rec + 4)
        tables.append((tag, csum, off, length))
    body = bytearray()
    records = []
    cursor = 12 + 16 * num_tables
    for tag, csum, off, length in tables:
        pad = (-cursor) % 4  # 4 字节对齐
        body += b"\0" * pad
        cursor += pad
        records.append(struct.pack(">4sIII", tag, csum, cursor, length))
        body += data[off:off + length]
        cursor += length
    out = bytearray(struct.pack(">IHHHH", sfnt_ver, num_tables, sr, es, rs))
    for rec in records:
        out += rec
    out += body
    return bytes(out)


def resolve_sc_font(path: str, cache_dir: str = None) -> str:
    # 对外入口：path 为含 SC 面的 .ttc 时返回缓存的单面 ttf 路径，否则原样
    # 返回。提取产物按 (路径, mtime, size) 键落盘缓存，原子替换防半写。
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
        cached = _MEMO.get(key)
        if cached and os.path.exists(cached):
            return cached
        if not path.lower().endswith(".ttc"):
            return path
        with open(path, "rb") as f:
            data = f.read()
        face_off = select_sc_face(data)
        if face_off is None:
            return path
        out_bytes = extract_face(data, face_off)
        cache_dir = cache_dir or os.path.join("config", "font_cache")
        os.makedirs(cache_dir, exist_ok=True)
        tag = f"{st.st_size:x}{st.st_mtime_ns:x}"
        out_path = os.path.join(
            cache_dir, f"{os.path.basename(path)}.{tag}.sc.ttf")
        if not os.path.exists(out_path):  # 磁盘缓存命中则不重写
            fd, tmp = tempfile.mkstemp(dir=cache_dir, suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(out_bytes)
                os.replace(tmp, out_path)  # 原子替换
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise
        _MEMO[key] = out_path
        return out_path
    except Exception:
        return path  # 任何失败回落原路径（第 0 面渲染，不阻断启动）
