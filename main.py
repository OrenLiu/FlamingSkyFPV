"""FlamingSkyFPV 入口。--frames N 用于自动化冒烟（N 帧后自动退出）；
可选位置参数 = 要安装的 .fspak 扩展包路径（双击打开，spec 2026-12-04）。"""
import argparse
import logging
import os


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="FlamingSkyFPV 开源 FPV 穿越机模拟器")
    parser.add_argument("--frames", type=int, default=None,
                        help="运行 N 帧后退出（冒烟测试）")
    parser.add_argument("pak", nargs="?", default=None,
                        help="要安装的 .fspak 扩展包路径（文件关联双击打开）")
    return parser.parse_args(argv)


def main():
    args = parse_args()
    pak_path = None
    if args.pak:
        # 双击打开的包路径：存在且后缀正确才路由到安装屏，否则警告后忽略
        if os.path.isfile(args.pak) and args.pak.lower().endswith(".fspak"):
            pak_path = os.path.abspath(args.pak)
        else:
            logging.getLogger(__name__).warning(
                "忽略无效的扩展包参数：%s", args.pak)
    import bootstrap
    bootstrap.ensure_user_files()  # 数据根 chdir + 缺失辅助文件生成(先于一切相对路径 IO)
    import log_setup
    log_setup.setup_logging()      # 日志双写 stderr + logs/<启动时间>.log（须在 chdir 后）
    logging.getLogger(__name__).info(
        "FlamingSkyFPV starting, frames=%s pak=%s", args.frames, pak_path)
    from app import App
    app = App()
    try:
        app.run(max_frames=args.frames, pak_path=pak_path)
    finally:
        app.save_all()
        app.msp_server.stop()  # 退出显式停服：释放端口可重绑（未启动时幂等空操作）
        logging.getLogger(__name__).info("FlamingSkyFPV exiting")


if __name__ == "__main__":
    main()
