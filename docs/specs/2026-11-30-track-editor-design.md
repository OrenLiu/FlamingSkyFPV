# 赛道编辑器设计（第 3.2 期）

日期：2026-11-30
状态：已获用户批准（方案 A + 四项裁定：全量范围 / project 目录 / 共享生成器库 / 参考图平铺地面）

## 1. 背景与范围

todo.md 3.2 期：实现所见即所得的赛道编辑器。首页菜单新增「赛道编辑」入口，选择场景后搭建赛道。**全量一次做完**（用户裁定），包含：

- 3D 编辑视图：相机导航、点击/框选、移动/旋转/缩放手柄、Ctrl 精准调整、剪贴板；
- 工具栏：保存/另存为/导出为赛道/退出、检查点显示模式切换、手柄模式切换、参考图管理；
- 检查点设置面板（顺序管理）；选中物体信息面板（含材质替换、生成器参数）；
- 物件栏：生成器 / 基础模型 / 检查点三类物件；
- 生成器：用户 Python 脚本按参数批量生成模型与检查点，工程文件保留生成器信息可二次编辑；
- 参考图：用户添加底图，平铺地面（用户裁定），可调透明度与覆盖方式（最上层/可遮挡）；
- 撤销/重做与全套快捷键。

**里程碑外（明确不做）**：编辑器内试飞预览、生成器脚本沙箱、多工程同时打开、检查点形状编辑器（沿用 barrier 模板）、网络协作。

## 2. 总体架构（方案 A：应用层自绘编辑器）

```
screens/track_editor.py ──→ editor/（新包，纯逻辑：仅标准库+glm）
screens/editor_render.py      ├─ commands.py（撤销/重做命令栈）
                              ├─ generators.py（生成器加载+执行）
                              └─ picking.py（射线/框选/投影/手柄数学）
        ──→ project_store.py（新，工程数据模型+读写+导出，纯逻辑）
        ──→ track_loader.py / scene_loader.py（复用解析与格式约定）
        ──→ StaticMeshCache（从 flight.py 抽出的静态模型渲染公共模块）
```

- 依赖方向与既有纪律一致：`screens → editor/* → project_store/track_loader`；`editor/*`、`project_store` 不 import 渲染/UI/pybullet。
- 物理不参与编辑器；拾取为自研射线数学（避开 bullet rayTest 的坑）。
- 轮廓/箭头/手柄/参考图 quad 用原生 GL 直绘（`render_scene` 钩子内，自带极简位置+颜色 line shader，跟随 `camera.get_view_mat()` + `soup3D.get_projection_mat()`）。
- 障碍物模型渲染复用 `rend_cached` 静态路径（从 flight.py 抽公共模块，两页共用）。
- 生成器执行类比 `shaderpacks/`：`importlib` 加载本地用户脚本，不做沙箱（本地信任先例）。

## 3. 文件格式

### 3.1 工程文件（`project/{工程标识}/`，新增用户内容目录，.gitignore 同 scene/track 惯例）

```
project/my_track/
├─ config.json
├─ ref_0.png     # 参考图（添加时拷入工程目录）
└─ tex_0.png     # 贴图替换图（选图时拷入）
```

`config.json` 是 track config 的超集：

```json
{
  "name": "显示名",
  "scene": "场景标识",
  "takeoff": [x, y, z, yaw°],
  "start_is_end": false,
  "generators": [ {"gid": "g1", "id": "multi_gate", "params": {"n": 5}} ],
  "models": [ {"type": "...", "pos": [x,y,z], "toward": [w,x,y,z], "size": [sx,sy,sz],
               "texture": {"选项名": [r,g,b] 或 "tex_0.png"}, "gid": "g1（可省略）"} ],
  "checkpoint": [ {"type": "...", "pos": [x,y,z], "toward": [w,x,y,z], "size": [sx,sy],
                   "gid": "可省略"} ],
  "references": [ {"file": "ref_0.png", "pos": [x,y,z], "yaw": 0, "size": [w,h],
                   "opacity": 0.5, "top": true} ]
}
```

- 坐标/四元数约定与 track 完全一致：渲染系 Y-up、`(w,x,y,z)`、检查点 size 二分量、模型 size 三分量。**编辑器内部一律渲染系，零换算**。
- 同 `gid` 成员构成生成器组；组参数存 `generators[]`，成员仅引用。
- `references` 的 size 为世界尺寸（米）。

### 3.2 生成器（`barrier/generators/{id}/`，共享库，用户裁定）

```
barrier/generators/multi_gate/
├─ config.json   # {"name": "多连门", "params": [{"key": "n", "label": "门数",
│                #    "type": "int", "default": 5, "min": 1, "max": 20, "step": 1}]}
└─ gen.py        # def generate(params) -> {"models": [...], "checkpoint": [...]}
```

- `generate` 返回条目 schema 与 track config 的 models/checkpoint 条目**完全相同**（type/pos/toward/size/texture）。
- 参数类型：`int / float / enum / bool`（enum 带 `options` 列表）；UI 由 schema 自动生成表单。
- 交互：物件栏点生成器 → 参数表单弹窗 → 确认整组生成并全选；选中组内任一成员，「选中物体信息」面板显示生成器卡片（参数可改 → 「重新生成」整组替换，一条撤销命令）。

### 3.3 导出为赛道

- 剥离 `generators/references/gid` 字段，写 `track/{赛道标识}/config.json`；工程内被引用的贴图拷入赛道目录。
- 原子写：先写临时文件，全部资源拷贝完成后改名。
- 导出后立即用 `track_loader` 语义反向自校验（≥1 检查点、scene 存在、type 可解析）；失败弹窗报因，不留半成品。

## 4. 3D 视图交互

### 4.1 相机（编辑器自由相机）

- 滚轮：沿视线前后（指数步长）；中键拖动：旋转（yaw/pitch）；Shift+中键：屏幕平面平移。
- 初始位姿：场景 takeoff 上方后退、俯视向场景中心。
- `soup3D.camera.goto/turn`（绝对角语义），仅编辑器页驱动。

### 4.2 拾取

- 点击：屏幕点 → 逆 view/proj → 世界射线 → 射线-OBB 最近命中（模型=包围盒×变换；检查点=平面多边形；参考图=地面矩形）；不中则清空选择。
- 场景地面落点（放置物件/粘贴锚点）：射线对场景 mesh 三角形求交（numpy 向量化，仅点击时执行）。
- 框选：空白处左键拖出屏幕矩形；物件包围盒屏幕投影与矩形相交即选中。

### 4.3 变换手柄

- 三模式（`g/r/s` 与工具栏同步）：移动=三轴箭头+三平面片；旋转=三色圈；缩放=三轴方块+中心统一缩放。
- 多选锚点=包围盒中心；手柄屏幕尺寸恒定（线长随距离补偿）。
- 拖拽数学：移动=屏幕射线与轴直线最近点参数；旋转=鼠标绕锚点的屏幕角度差映射轴角；缩放=沿轴投影距离比。
- **Ctrl=精准模式**：移动 0.5 m、旋转 15°、缩放 0.1 步进量化。
- 数值输入框与手柄双向同步，改数值同样构成撤销命令。

### 4.4 剪贴板与放置

- Ctrl+C/V：粘贴到鼠标射线与地面交点（保持复制时相对锚点偏移）；无有效交点时原位 +X 偏移 1 m。Delete 删除。
- 物件栏点击物件进入「放置模式」：下次点击场景地面放置；Shift+点击连续放置；Esc/右键退出。

### 4.5 快捷键

| 键 | 用途 |
| --- | --- |
| s / g / r | 手柄 缩放/移动/旋转 |
| ctrl+z / ctrl+shift+z | 撤销 / 重做 |
| ctrl+a / ctrl+shift+a | 全选 / 全不选 |
| ctrl+c / ctrl+v | 复制 / 粘贴 |
| Delete | 删除选中 |
| Esc | 退出放置模式/清选 |

### 4.6 事件路由（关键约束）

仅当 `io.want_capture_mouse/keyboard` 为 False（鼠标不在 UI 窗口、无输入框聚焦）时消费 3D 交互事件；中央 3D 区域不放任何拦截鼠标的 imgui 窗口。

## 5. 编辑器绘制内容

- 检查点轮廓：GL 线画 shape 多边形（含选中高亮色）；显示模式两档（用户可调）：序号标注 / 朝向箭头，投影检查点中心到屏幕用 imgui 背景层绘制（复用 `race.project_marker` 数学）。
- 起飞位姿：十字+朝向箭头（GL 线）+「起飞」标注；作为特殊物件可选中，用手柄编辑（旋转仅 yaw 有意义，允许全姿态但导出取 yaw）。
- 选中高亮：OBB 线框描边。
- 参考图：贴地 quad（纹理），`top=true` 时关深度测试绘制（最上层）；透明度由工具栏滑条调。
- 物件栏资产的 barrier type 解析失败：该物件画占位线框，物件栏项禁用+提示。

## 6. UI 布局

- **工具栏**（顶部横条）：保存 / 另存为 / 导出为赛道 / 退出（未保存确认）；检查点显示模式切换；手柄模式三选；添加参考图；参考图透明度滑条；覆盖方式切换。
- **检查点设置**（左上）：按穿越序列出「#n 名称」，点击选中同步 3D 高亮，▲▼调顺序。
- **选中物体信息**（左下）：类型/名称；pos/yaw/size 数值输入；材质替换卡（holder 选项 → 颜色三滑条或贴图文件）；生成器组参数卡+「重新生成」；多选显示「已选 N 件」+批量删除/复制。
- **物件栏**（右侧）：生成器 / 基础模型（`barrier/models` 枚举）/ 检查点（`barrier/checkpoint` 枚举）三分区。
- **文件选择**：自绘简易 imgui 文件浏览器（目录列表+图片过滤），参考图与贴图共用。
- **入口**：首页新增「赛道编辑」→ 工程选择页（列表+新建/编辑/复制/删除，删除需确认）。

## 7. 撤销/重做（editor/commands.py）

命令模式，栈深 100：`AddObjects / DeleteObjects / Transform(批量 before→after) / ReorderCheckpoints / RegenerateGroup / TextureChange / ReferenceChange`。保存不清栈（脏标记另作对比）。

## 8. 错误处理

- 工程损坏/字段非法 → 列表标 invalid 带原因，不入编辑器（scene/track 惯例）。
- 生成器脚本异常/返回非法 → 弹窗报错，本次生成整体回滚。
- 导出自校验失败 → 弹窗提示，不写半成品（临时文件+原子改名）。
- barrier 资产缺失 → 物件栏禁用+提示；已放置物件占位线框。

## 9. 测试计划（新增 test/，既有基线不动）

- `test_project_store.py`：读写往返、生成器组信息保留、导出→`list_tracks` 回读兼容、贴图/参考图拷贝、损坏容错。
- `test_editor_generators.py`：参数 schema 解析、脚本执行产出、坏脚本回滚。
- `test_editor_picking.py`：射线-OBB、逆投影、框选判定、轴拖拽数学、Ctrl 步进量化。
- `test_editor_commands.py`：各命令 undo/redo、复合操作（重新生成）。
- 冒烟：`python main.py --frames N` 进编辑器页不崩；UI 细节手动验收。
