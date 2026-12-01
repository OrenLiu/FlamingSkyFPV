# 竞速赛道模式设计（三期）

日期：2026-11-29
状态：已获用户批准（架构方案 A + 四项语义裁定）

## 1. 背景与范围

todo.md 三期：实现**赛道文件的读取和记时功能**（赛道编辑器不在本期范围）。内容：

- `barrier/checkpoint/{id}.json`（检查点形状）、`barrier/models/{id}/`（障碍物模型+config）、`track/{id}/config.json`（赛道）三类用户内容的读取；
- 「开始飞行 → 竞速赛道」入口：选场景 → 选赛道 → 设圈数（默认 3）→ 加载场景+障碍物，先自由飞行；
- 点「开始比赛」→ 发令声 → 按序穿越方向性检查点 → 完成全部圈数后查看成绩。

### 已裁定的语义（用户确认）

| 问题 | 裁定 |
| --- | --- |
| 检查点 pos 与 shape/size 关系 | **pos=形状局部原点**（矩形时为角），shape 顶点直接乘 size 后旋转平移 |
| 正向穿越方向 | 从检查点局部 **−Z 侧穿向 +Z 侧**（局部 +Z 为门的"前进方向"；反向穿越不计数） |
| 发令阶段机体处理 | **不锁定**；发令期间（第一声起至最后一声止）机体位移超过 **0.5 m** → 显示「取消资格：抢跑」并结束比赛 |
| 成绩呈现 | **总时间 + 各圈用时**，附「再赛一次」（回发令重跑）与「返回」 |

## 2. 总体架构（方案 A）

新增两个**顶层纯逻辑模块**（不 import 渲染/UI 库，与 physics/input 同级依赖纪律），`screens/flight.py` 扩展双模式：

```
screens/flight.py ──→ track_loader.py（新）──→ 仅标准库
                 ──→ race.py（新）      ──→ 仅标准库/glm
                 ──→ physics/world.py（扩展障碍碰撞）
```

- `track_loader.py`：仿 `scene_loader.py` 惯例——枚举/校验、invalid 标记不剔除、异常带原因。
- `race.py`：比赛状态机 + 检查点穿越几何判定，全部可单测。
- 飞行主循环 / MSP / OSD / Esc 菜单零重复。

## 3. 坐标与数据约定（统一规则）

- track config 内所有 `pos`/`takeoff`/`toward` 一律按**渲染系（Y-up，与 OBJ 同视角）**解读；四元数格式 `(w, x, y, z)`。
- 加载时统一基变换到 bullet Z-up 系：pos `(x, -z, y)`，四元数 `C⁻¹·q·C`（C 为 world.py 现有基变换四元数；渲染用原值不换算）。
- `takeoff = [x, y, z, yaw°]`：前三维同 pos 换算，yaw 为绕渲染系 Y 轴角度，转 bullet 系绕 Z 轴姿态（实现期用基变换推导并以测试锚定符号）。
- `size`：模型逐轴 3 分量（倍数缩放）；检查点 2 分量（shape 的 x/y 缩放），缺维容错补 1。
- 障碍物 `texture` 段：`{选项名: [r,g,b] 浮点列表}` = 颜色材质（去贴图设 Kd）；`{选项名: "文件名"}` = 赛道目录内贴图替换。选项名经 barrier config 的 `holder`（选项名→原贴图文件）匹配到 MTL 中的材质。

## 4. 模块设计

### 4.1 track_loader.py

- `load_checkpoint_def(cid, barrier_root="barrier")` → 检查点模板 `{name, shape=[(x,y)...]}`；shape 校验 ≥3 顶点、偶数分量。
- `load_barrier_model(mid, barrier_root="barrier")` → `{dir, name, model, holder}`；校验模型文件存在。
- `list_tracks(track_root="track", scene=None)` → `[TrackInfo]`：
  - 枚举 `track/*/config.json`，逐项校验：`scene` 字段指向存在的场景；`models[].type`/`checkpoint[].type` 能解析；非法标 `valid=False` 带原因（不剔除）。
  - `scene` 参数过滤（None=全部）。
- TrackInfo 预解析产物（bullet 系，供 race/渲染直接消费）：
  - `takeoff_pos`、`takeoff_quat`、`start_is_end`（圈数是进入时 UI 设置，不是赛道文件字段）；
  - `checkpoints[]`：每个含 origin、法线 n（局部 +Z 经 toward 旋转）、世界多边形顶点（shape×size→旋转→平移）、包围盒；
  - `models[]`：render 系 pos/toward/size 原值 + 解析后的材质替换表 + OBJ 路径。

### 4.2 race.py

**穿越判定（纯几何，bullet 系）**：

- 状态机自持上一 tick 机体位置；对当前目标门做线段-平面检测：
  1. prev/cur 相对门平面的有符号距离异号，且方向为 **−Z→+Z**（d_prev<0 ∧ d_cur≥0）；
  2. 线段与平面交点在多边形内（射线法）→ 通过。
- 解析求交无隧穿盲区（30 m/s × 1/60 tick = 0.5 m/步仍在段内）。

**状态机**：

```
idle（自由飞行，「开始比赛」按钮）
→ countdown：机体 reset 到 takeoff；三声 440 Hz 短音（各 1/8 s，每秒一声）后随机 0.1~3 s 播 880 Hz 终声（0.5 s）（2026-11-29 用户改定：原 392/783.99 Hz 各 1 s）
    └ 逐 tick 判定位移 >0.5 m → dq「取消资格：抢跑」
→ racing：最后一声起跳仿真时钟计时；按序穿门
    圈序列：start_is_end=true → 整场 [0] + (1,…,n-1,0)×laps——圈边界的一次门 0
    穿越同时结算上一圈并开始下一圈（共享首门，2026-12-01 用户修正；原
    「0,1,…,n-1,0 每圈重复穿首门」实现有误）；false → 0,1,…,n-1 每圈
→ finished：总时间+各圈用时；「再赛一次」→ countdown 重置；「返回」
```

- 计时基准 `_flight_time_s` 仿真时钟（Esc 暂停即暂停比赛）。
- 对外接口：`update(pos, sim_time_s)` 返回事件列表（gate_passed / lap_done / race_finished / countdown_beep / race_start / dq），UI/音频由 flight.py 消费——发令时间线也走仿真时钟（Esc 暂停即暂停发令节奏），音频播放为异步不回调逻辑。

### 4.3 physics/world.py 扩展

- `load_barrier_mesh(obj_path, pos_b, quat_b, size)`：`parse_obj_collision` 顶点先乘 size（局部 Y-up 逐轴）→ 转 bullet → quat_b 旋转 + pos_b 平移 → `GEOM_MESH` mass=0 刚体；id 记入 `self._static_bodies` 集合（初始含场景 mesh body）。
- **CCD 归属扩展**：`step()` 内三处 `rs[0] == self._mesh_body` 与 cps `getClosestPoints(self._body, self._mesh_body)` 改为 `_static_bodies` 集合判定——薄壁障碍物同样受防隧穿保护；单场景 mesh 既有行为逐位不变（回归锚定）。
- 卸载：teardown 销毁全部障碍刚体。

### 4.4 障碍物渲染（flight.py）

- 每 models 条目独立 `open_obj`（不做实例化，量小）；材质替换在 MTL 加载层完成：`open_mtl(data_only=True)` 返回 Data 改内部参数后 `make()`，不可行则自解析 MTL 文本构造 dict（实现期定，测试锚定两条路径均可产出替换后材质）。
- 实例变换：render 系 pos/toward 原值 + size 逐轴倍数；复用 `rend_cached` 静态渲染路径。

### 4.5 发令声

- numpy 合成三角波（440.00 Hz ×3 每秒一声各 1/8 s、880.00 Hz 终声 0.5 s）int16 → `pygame.mixer` + `sndarray`。
- mixer 初始化失败（无声环境）→ 静默降级（log 警告）；发令节奏与计时照常按时间推进，画面配文字提示（「哔…」/「开始！」类）。
- 终声播放时机 = 第三声后随机 0.1~3 s，随机源 `random.uniform`，比赛逻辑只依赖时间线不依赖音频回调。

### 4.6 UI 流程与 HUD（flight.py）

- 开始飞行 → 模式选择（**两个方形按钮，当前模式高亮**——2026-11-29 用户改定，替代 radio 勾选）→ 竞速：**赛道浏览器页**（同日改定，替代「选场景→选赛道→圈数」三级流）：
  - 右侧：全部赛道列表（`track/` 全量，点击选中、选中项高亮）；
  - 左侧：选定赛道信息——场景封面、赛道名、场景名、检查点数量、障碍物数量、飞行圈数输入（默认 3，1~99）、「开始飞行」按钮（所属场景不可用则禁用）。
- 加载即把机体放 takeoff，自由飞行（idle）；屏幕按钮「开始比赛」。
- **不显示**顶部发令/圈数/用时信息条（2026-11-29 用户改定，仅保留检查点标注与成绩面板）。
- **下一门标注**：门包围盒中心（render 系）→ `soup3D.camera.get_view_mat()` + `proj_fov`/视口 → 屏幕坐标 → imgui 背景层绘制：
  - 机体在门 −Z 侧（方向正确）→ 绿色圆圈；
  - 机体在门 +Z 侧（方向反了）→ 红色叉；
  - 视锥外/机后不画。
- **判罚呈现**（2026-11-29 用户改定，替代弹窗）：判罚（抢跑 DQ）时屏幕中央横贯左右的半透明红条+判罚文案，4 仿真秒后自动消失并复位 idle（自由飞行，机体位置不动）。
- virtual_fc 模式：OSD 照常，检查点标注/判罚红条叠加其上。

## 5. 错误处理

- track/barrier/checkpoint 解析失败 → invalid 标记 + 原因显示（列表页可见）；
- `track.scene` 指向不存在场景 → 该赛道 invalid；
- 音频初始化失败 → 静默降级；
- 比赛进行中无已知异常路径；Esc 暂停语义与飞行一致。

## 6. 测试计划（补进 test/，现有 71 项基线不动）

- **test_track_loader.py**：示例 `track/test_trk`+`barrier/` 解析、Y-up→bullet 换算锚点、invalid 标记（缺模型/缺 type/缺场景）。
- **test_race.py**：正向穿越计数、反向不计数、门外绕行不计数、棱角外穿平面不计数、跨 tick 高速穿越、圈计时与多圈、start_is_end 两种序列、抢跑 0.5 m DQ、随机发令窗口不改判定。
- **test_world.py 增补**：障碍碰撞体存在性与 CCD 集合归属（既有用例全绿回归）。
- **音频**：合成函数纯 numpy 可单测（频率/时长/波形），播放层薄不单测。

## 7. 里程碑外（明确不做）

赛道编辑器、障碍物实例化渲染优化、最佳成绩持久化（本地排行）、网络对战。
