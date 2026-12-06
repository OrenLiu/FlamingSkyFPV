"""生成器库（3.2 赛道编辑器）：barrier/generators/{id}/ 的加载与执行。

纯逻辑模块：标准库 + project_store（条目校验复用），不 import 渲染/UI。
脚本契约：gen.py 顶层定义 generate(params) -> dict，键 "models"/"checkpoint"
为条目列表，条目 schema 与 track config 完全一致。执行类比 shaderpacks
（importlib 本地加载，不做沙箱——本地用户脚本信任先例）。
模块缓存按 (路径, mtime_ns+size)：脚本改后重跑即生效，无需重启。

参数类型全集（config.json 的 params[] 各条目 "type" 取值）：
  type    值类型                 编辑器控件        default 示例      专属字段
  int     整数                   数字输入(取整)    3                 min/max/step
  float   浮点                   数字输入          3.0               min/max/step
  bool    布尔                   勾选框            true              —
  enum    枚举值(字符串)         下拉框            "a"               options(见下)
  color   [r,g,b] 0.0-1.0 浮点   色板              [0.2, 0.5, 1.0]   —
  text    字符串                 文本框            "文字"             —
  file    文件路径字符串         文本框+浏览按钮   "/path/to/file"   —
enum 的 options 为 [["值", "显示名"], …]；min/max/step 仅数值类型生效。

创建手柄（handles，可选输出键）：generate 返回 dict 可带 "handles" 列表，
每条 = 新生成器的「再生成入口」，字段：
  gen     目标生成器 id（必填）
  params  目标生成器参数 dict（可省略＝用其默认参数）
  pos     新生成器脚本原点在本生成器脚本局部系中的位置 (x,y,z)（必填）
  toward  相对本生成器组的朝向 (w,x,y,z)（默认单位四元数）
  scale   相对本生成器组的缩放因子（默认 1.0，须为正）
  carrier 挂载载体在本输出物件列表（models+checkpoint 合并序）中的
          序号（默认 0）；编辑器选中载体所在组时显示手柄，点击即按
          世界换算（父组 pos/toward/scale ∘ 手柄局部数据）新建生成器。
  display 标记显示位置 (x,y,z)，同局部系（可省略＝回落 pos）——显示
          位置与生成锚点分离：标记画在 display，点击仍在 pos 建组。
手柄数据留在脚本局部系——父组的旋转/缩放/平移自动传导至新生成器。"""
import importlib.util
import json
import logging
from dataclasses import dataclass
from pathlib import Path

from project_store import (parse_model_entry, parse_checkpoint_entry,
                           parse_handle_entry)

log = logging.getLogger(__name__)


class GeneratorError(Exception):
    """生成器脚本执行/返回非法"""


@dataclass
class ParamDef:
    key: str
    label: str
    type: str            # int / float / enum / bool / color / text / file
    default: object
    min: float = None
    max: float = None
    step: float = None
    options: list = None  # enum 的 [(值, 显示名), ...]


@dataclass
class GeneratorDef:
    id: str
    name: str
    params: list         # [ParamDef]


def _parse_param(e: dict) -> ParamDef:
    t = str(e["type"])
    if t not in ("int", "float", "enum", "bool", "color", "text", "file"):
        raise ValueError(f"不支持的参数类型: {t}")
    opts = None
    if t == "enum":
        opts = [(str(o[0]), str(o[1])) for o in e["options"]]
    default = e["default"]
    if t == "color":
        # 颜色：3 个 0.0-1.0 浮点数的列表（渲染端线性 RGB 约定）
        try:
            c = [float(x) for x in default]
        except (TypeError, ValueError):
            raise ValueError(f"颜色 default 须为数字列表: {default!r}")
        if len(c) != 3 or any(x < 0.0 or x > 1.0 for x in c):
            raise ValueError(f"颜色 default 需要 3 个 0.0-1.0 浮点数: {default!r}")
        default = c
    elif t in ("text", "file"):
        default = str(default)
    return ParamDef(key=str(e["key"]), label=str(e["label"]), type=t,
                    default=default, min=e.get("min"), max=e.get("max"),
                    step=e.get("step"), options=opts)


def load_generator(gid: str, root="barrier/generators") -> GeneratorDef:
    d = Path(root) / gid
    data = json.loads((d / "config.json").read_text(encoding="utf-8"))
    return GeneratorDef(id=gid, name=str(data["name"]),
                        params=[_parse_param(e) for e in data.get("params", [])])


def list_generators(root="barrier/generators") -> list:
    root = Path(root)
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        if d.is_dir() and (d / "config.json").is_file():
            try:
                out.append(load_generator(d.name, root))
            except Exception as e:
                log.warning("invalid generator '%s': %s", d.name, e)
    return out


def default_params(gdef: GeneratorDef) -> dict:
    return {p.key: p.default for p in gdef.params}


_mod_cache = {}   # (gen_path, mtime) -> module


def _load_module(gen_py: Path):
    # 有效性判据 = (mtime_ns, size)：粗粒度 mtime（tmpfs 约 4ms 一档）下
    # 同 tick 内快速重写脚本会 mtime 相同，size 兜底保证改脚本必重载
    stamp = (gen_py.stat().st_mtime_ns, gen_py.stat().st_size)
    key = str(gen_py)
    cached = _mod_cache.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    spec = importlib.util.spec_from_file_location(
        f"flame_gen_{gen_py.parent.name}", gen_py)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _mod_cache[key] = (stamp, mod)
    return mod


def run_generator(gdef: GeneratorDef, params: dict,
                  root="barrier/generators") -> dict:
    """执行生成器；返回 models/checkpoint（ModelObj/CheckpointObj 列表，
    gid 未填由调用方统一分配）与 handles（创建手柄 dict 列表，见模块
    docstring 契约）。任何脚本异常/返回非法都转 GeneratorError（调用方
    回滚）。"""
    try:
        mod = _load_module(Path(root) / gdef.id / "gen.py")
    except Exception as e:
        raise GeneratorError(f"生成器脚本加载失败: {e}") from e
    fn = getattr(mod, "generate", None)
    if not callable(fn):
        raise GeneratorError("gen.py 缺顶层 generate(params) 函数")
    try:
        out = fn(dict(params))
        models = [parse_model_entry(e) for e in list(out.get("models", []))]
        cps = [parse_checkpoint_entry(e)
               for e in list(out.get("checkpoint", []))]
        handles = [parse_handle_entry(h) for h in list(out.get("handles", []))]
    except GeneratorError:
        raise
    except ValueError as e:
        raise GeneratorError(f"生成器输出非法: {e}") from e
    except Exception as e:
        raise GeneratorError(f"生成器执行失败: {e}") from e
    for o in models + cps:
        o.gid = None
    return {"models": models, "checkpoint": cps, "handles": handles}
