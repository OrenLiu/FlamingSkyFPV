# FlamingSkyFPV 扩展包（.fspak）设计文档

日期：2026-12-04
状态：已经用户批准（方案 A：独立 fspak/ 模块 + 专用安装屏）

## 1. 背景与目标

模拟器的资源（场景、赛道门、着色器包等）目前只能手工拷贝目录安装。本功能提供
一站式分发格式 `.fspak`：资源压缩包，双击即可安装；设置页提供系统文件关联的
「绑定 / 解绑」。安全模型分两级：

- **程序文件**（Python / 着色器源码 / 脚本 / 可执行）：安装前必须经用户确认
  来源可信（与 shaderpacks 现行信任模型一致——不做沙箱，只做确认门）。
- **重要文件保护**：包内任何条目试图落在资源白名单目录之外（含 config/、
  主体程序、路径逃逸）→ **整包拒绝**，不落盘任何文件，弹错误提示。

**不做**：macOS 绑定（需 .app 构建期声明，运行时无法补绑）、单实例转发
（运行中再次双击会启动第二个进程）、包卸载管理、设置页内文件浏览。

## 2. 包格式与校验（fspak/inspect.py）

格式 = zip。包内路径直接映射数据根（bootstrap chdir 后的 cwd）。

**白名单目录**（唯一允许写入的落点；2026-12-04 fspak-export 扩为五选一）：
`scene/`、`shader_packs/`、`track/`、`barrier/`、`project/`。

**整包拒绝条件**（弹错误信息，零落盘）：

- 条目路径逃逸：绝对路径（`/…` 或带盘符）、含 `..` 段、空段
- 条目不在五个白名单目录下（覆盖 `config/`、主程序等一切其他路径）
- zip 条目为符号链接 / 硬链接类型
- 解压总大小（未压缩累计）超过上限，默认 2 GB（防 zip 炸弹）

**程序文件判定**（触发模态信任确认），按扩展名：

| 类别 | 扩展名 |
|---|---|
| Python | `.py` `.pyw` `.pyc` |
| 着色器 | `.glsl` `.vert` `.frag` `.shader` `.comp` `.geo` `.tesc` `.tesl` |
| 脚本/可执行 | `.sh` `.bat` `.cmd` `.ps1` `.exe` `.dll` `.so` `.dylib` |

**覆盖检测**：包内文件与数据根已有文件路径冲突 → 不拒绝，但列入确认框的
「将覆盖」清单。

**产物 `InstallPlan`**：纯 dataclass（条目列表、程序文件列表、覆盖列表、
包名、错误原因、是否合法），校验逻辑零 UI / 零落盘依赖，pytest 直接测。
包允许含多个顶层白名单目录（如 `scene/A/` + `track/B/`）；展示名 = 排序后
第一个条目路径的前两段（如 `scene/bando_factory`；路径仅一段时取该段）。

## 3. 安装（fspak/installer.py）

- 输入：合法 `InstallPlan` + zip 路径。
- 落盘：逐条目解压；目标路径再次过白名单校验（纵深防御，防 TOCTOU 式构造）；
  普通文件先写 `<目标>.fspak_tmp` 再原子改名，目录 makedirs。
- 失败处理：任一条目失败即停，报告已完成条目数与失败原因；**不做事务回滚**
  （半装状态提示用户重新安装覆盖即可，与「覆盖写」语义一致）。
- 安装后不主动刷新任何运行时状态：场景 / 画质包 / 赛道列表由各自 loader
  在下次进入对应页面时自然重新枚举。

## 4. 双击启动路由（main.py / app.py）

- `main.py` 接受一个可选位置参数：`.fspak` 文件路径（校验存在 + 后缀，
  非法则日志警告并忽略，不崩）。
- App 首屏：带包路径启动时切到 `PakInstallScreen` 而非主菜单。
- `PakInstallScreen`（screens/pak_install.py）展示：
  - 包名与内容概要（各类资源条目计数）
  - 覆盖清单（若有）
  - 程序文件警告（若有）：列出文件，且必须显式点击「我已确认来源可信」
    复选框后「安装」按钮才可用
  - 错误态（整包拒绝）：显示错误原因 + 仅「返回主菜单」按钮
  - 完成 / 拒绝（「取消安装」）→ 主菜单
- 屏内交互状态机抽成可测纯逻辑（输入 plan + 用户动作 → 状态迁移）。

## 5. 系统文件关联（fspak/association.py）

按平台门控，入口两个：`bind_fspak_association()` / `unbind_fspak_association()`，
返回 (成功?, 消息)。

**Linux**（源码运行与打包版同机制，XDG）：

- MIME 类型 `application/x-flamingsky-fspak`：写
  `~/.local/share/mime/packages/x-flamingsky-fspak.xml`（glob `*.fspak`）
- 桌面项：`~/.local/share/applications/flamingsky-fpv-fspak.desktop`，
  `Exec=<启动命令> %f`（`%f` = 单本地文件路径，即 argv[1]）
  - 启动命令：源码运行 = `sys.executable` + `main.py` 绝对路径；
    打包版 = `sys.executable`（PyInstaller exe）
- 默认应用：`~/.config/mimeapps.list` 的 `[Default Applications]` 段
- 注册后调用 `update-mime-database` / `update-desktop-database`（不存在则
  静默跳过——文件本身已生效，仅刷新时机问题）
- 解绑 = 删上述三处注册点

**Windows**（`winreg`，仅标准库，Linux 上不导入）：

- `HKCU\Software\Classes\.fspak` 默认值 = ProgID `FlamingSkyFPV.fspak`
- `HKCU\Software\Classes\FlamingSkyFPV.fspak`：`(Default)` = 「FlamingSkyFPV
  扩展包」，`DefaultIcon` = icon.ico，`shell\open\command` = `"<命令>" "%1"`
- 解绑 = 删除上述键

## 6. 设置页集成（screens/settings.py）

底部新增「扩展包」一节：

- 当前绑定状态一行文字（已绑定 / 未绑定 / 检测失败）
- 「绑定 .fspak 文件」「解绑」两按钮；结果以文字行反馈（沿用本页
  无效包提示的反馈风格），不弹窗

## 7. 模块与依赖方向

```
fspak/__init__.py
fspak/inspect.py      # zip → InstallPlan（纯逻辑）
fspak/installer.py    # InstallPlan → 落盘（纯逻辑 + 文件 IO）
fspak/association.py  # 平台绑定/解绑（纯标准库）
screens/pak_install.py # 模态安装屏（UI，依赖 fspak/）
```

依赖方向沿用现约定：screens → fspak → 标准库；fspak 禁 import 渲染/UI 库。
`main.py` → `fspak.inspect`（仅参数校验）。

## 8. 测试计划

- `test/test_fspak_inspect.py`：白名单拒绝、路径逃逸拒绝、程序文件识别
  （三类扩展名各自）、覆盖检测、大小超限拒绝、链接条目拒绝（构造恶意 zip）
- `test/test_fspak_install.py`：正常安装落点、目录创建、覆盖写、
  白名单复检拦截
- `test/test_fspak_assoc.py`：临时 HOME 下验证 mime xml / .desktop /
  mimeapps.list 写出与解绑删除；Windows 分支 mock winreg
- `test/test_pak_screen.py`：确认流状态机——错误态仅返回、程序文件须
  勾选信任才可安装、取消不落盘
- 冒烟：源码运行 `python main.py <测试包.fspak>`（--frames 自动退出配合）
