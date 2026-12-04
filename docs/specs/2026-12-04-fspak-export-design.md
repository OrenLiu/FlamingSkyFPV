# 赛道编辑器外部导出（.fspak）设计文档

日期：2026-12-04
状态：已经用户批准（方案 A：fspak/exporter 通用打包器 + project_store 收集 + 弹窗新 kind）

## 1. 背景与目标

编辑器内「另存为」「导出为赛道」只落在本地数据根。本功能新增**外部导出**：把
工程文件 / 赛道文件连同（可选）其依赖资源打包为 `.fspak`，供分享、在其他机器
双击安装（安装链路 = 已有 fspak 安装屏）。

**不做**：外部导入（工程/赛道的 fspak 装回走既有双击安装链路，不做编辑器内
导入入口）、增量导出、导出历史。

## 2. 白名单扩容（fspak/inspect.py）

`WHITELIST_ROOTS` 由四目录扩为五：`scene`、`shader_packs`、`track`、`barrier`、
`project`。理由：工程包含 `project/<pid>/`，装回必须放行（用户裁定）。同步：
本 spec 出发修订《2026-12-04-fspak-design》§2 的白名单四选一为五选一；
README 双语「扩展包」小节措辞补「工程」。校验测试同步（`project/x` 收、
`config/` 仍拒）。

## 3. 打包器（fspak/exporter.py，新文件）

`write_pak(dest_path: str, entries: list[tuple[str, str]]) -> None`

- entries = `[(绝对源路径, 包内相对路径 arcname)]`
- 每 arcname 过白名单校验（复用 inspect 的规则；防调用方拼出非法包），违规抛
  `ValueError`
- 压缩写 `dest_path + ".tmp"` 后 `os.replace` 原子改名；目标已存在即覆盖
  （导出即最新）
- `zipfile.ZipFile(..., "w", zipfile.ZIP_DEFLATED)`；目录条目不显式写
  （zip 按文件条目隐含目录）
- 失败清理 tmp；fspak 依赖约束不变（纯标准库）

## 4. 条目收集（project_store.py）

统一返回 `[(绝对源, arcname)]` 清单；arcname 为数据根相对路径（正斜杠）。

- `collect_project_pak_entries(proj, include_barriers=True,
  include_generators=False, include_scene=True, project_root="project",
  barrier_root="barrier", scene_root="scene")`
  - 恒含：`project/<pid>/` 下全部文件
  - include_barriers：被引用的 `barrier/models/<mid>/`（`{m.type for m in
    proj.models}`）与 `barrier/checkpoint/<cid>.json`（`{c.type for c in
    proj.checkpoints}`）
  - include_generators：`barrier/generators/<g.id>/`（`{g.id for g in
    proj.generators}`）——仅工程导出暴露此开关（用户裁定）
  - include_scene：`scene/<proj.scene>/` 全目录
  - 被引用物件/生成器/场景在本地缺失 → `FileNotFoundError`（导出中止并提示）
- `collect_track_pak_entries(proj, track_id, staging_dir, include_barriers=True,
  include_scene=True, ...)`
  - 在 `staging_dir`（**调用方持有**——生命周期须覆盖到 write_pak 消费之后，
    2026-12-04 真值回归：自管 TemporaryDirectory 返回即删致源路径失效）作
    track_root 跑既有 `export_track`（复用剥离 gid/generators/references、
    拷贴图、load_track_dir 自校验），产出 `track/<track_id>/` 条目；
    调用方用后清理（track_editor.export_pak 以 mkdtemp+finally rmtree 兜底）
  - include_barriers / include_scene 同上（无生成器开关）

## 5. UI（screens/editor_ui.py / screens/track_editor.py）

### 菜单
「文件」菜单在「另存为…」后加「另存为(外部)…」，在「导出为赛道…」后加
「导出为赛道(外部)…」。点击：`ed.close_gen_op()` 后
`ed.dialog = ("export_pak", {"mode": "project"|"track", ...})`。

### 弹窗（draw_popups 新 kind `export_pak`）
- 标题：mode=project → 「另存为工程(外部)」；mode=track → 「导出为赛道(外部)」
- 参数一「文件名」：宽 input_text（完整导出路径，默认空）+ 右侧「浏览」按钮
  → `system_save_dialog`（新函数）：zenity `--file-selection --save
  --filename=<当前输入>`（过滤器 `*.fspak` | 所有文件），无 zenity 回退
  tkinter `asksaveasfilename`（defaultextension=".fspak"）；取消不改
- 参数二「打包物件」checkbox 默认开；子项「打包生成器」（缩进渲染，父项关闭
  时禁用置灰）默认关——**mode=track 不渲染子项**
- 参数三「打包场景」checkbox 默认开；关闭时弹窗内提示一行「未打包场景：安装
  方需本机已有该场景」；「打包物件」关闭时同理提示「未打包物件：安装方需
  本机已有对应物件定义」
- 「导出」按钮：路径空 → 行内错误；无 `.fspak` 后缀自动补；调
  `ed.export_pak(path, mode, 三开关)`；成功 → `ed.dialog=("info",
  {"msg": f"已导出到 {path}"})`（新增轻量 info 弹窗 kind，单「知道了」按钮）；
  失败 → 行内错误文本。「取消」关闭。

### system_save_dialog（editor_ui.py）
与 `system_open_dialog` 同构（zenity 优先、tk 回退、Tk root 缓存复用）；
返回路径字符串或 None。

### track_editor.py
`export_pak(path, mode, pack_objs, pack_gens, pack_scene) -> None`
（错误经 `ed.dialog` payload["error"] 行内反馈）：mode=project 用当前工程、
mode=track 用 `auto_pid(proj.name)` 作 track_id；调收集函数 + `write_pak`；
`log.info` 记录。

## 6. 依赖方向

fspak/exporter 不 import 工程/UI（纯通用）；project_store 不 import fspak
（只产出清单）；track_editor → project_store + fspak.exporter（screens →
两者单向，合规）。

## 7. 测试计划

- `test/test_fspak_exporter.py`：白名单 arcname 拦截；打出的包经 `inspect_pak`
  合法且条目/程序文件（`barrier/generators/x/gen.py`）识别正确；覆盖写已有
  文件
- `test/test_fspak_inspect.py` 增例：`project/x/config.json` 放行（白名单
  扩容回归）
- `test/test_pak_collect.py`：tmp 搭假工程（含贴图/引用模型/检查点/生成器/
  场景）断言两收集函数的条目集合、开关组合、缺失引用抛 FileNotFoundError、
  track 收集剥离 gid/generators（经 export_track 复用自证）
- 弹窗 UI 不单测（薄）；`system_save_dialog` 外部进程不测
