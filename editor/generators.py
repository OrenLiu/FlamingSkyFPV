"""生成器库（3.2 赛道编辑器）：barrier/generators/{id}/ 的加载与执行。

纯逻辑模块：标准库 + project_store（条目校验复用），不 import 渲染/UI。
脚本契约：gen.py 顶层定义 generate(params) -> dict，键 "models"/"checkpoint"
为条目列表，条目 schema 与 track config 完全一致。执行类比 shaderpacks
（importlib 本地加载，不做沙箱——本地用户脚本信任先例）。
模块缓存按 (路径, mtime_ns+size)：脚本改后重跑即生效，无需重启。"""
import importlib.util
import json
import logging
from dataclasses import dataclass
from pathlib import Path

from project_store import parse_model_entry, parse_checkpoint_entry

log = logging.getLogger(__name__)


class GeneratorError(Exception):
    """生成器脚本执行/返回非法"""


@dataclass
class ParamDef:
    key: str
    label: str
    type: str            # int / float / enum / bool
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
    if t not in ("int", "float", "enum", "bool"):
        raise ValueError(f"不支持的参数类型: {t}")
    opts = None
    if t == "enum":
        opts = [(str(o[0]), str(o[1])) for o in e["options"]]
    return ParamDef(key=str(e["key"]), label=str(e["label"]), type=t,
                    default=e["default"], min=e.get("min"), max=e.get("max"),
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
    """执行生成器；返回 ModelObj/CheckpointObj 列表（gid 未填，由调用方
    统一分配）。任何脚本异常/返回非法都转 GeneratorError（调用方回滚）。"""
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
    except GeneratorError:
        raise
    except Exception as e:
        raise GeneratorError(f"生成器执行失败: {e}") from e
    for o in models + cps:
        o.gid = None
    return {"models": models, "checkpoint": cps}
