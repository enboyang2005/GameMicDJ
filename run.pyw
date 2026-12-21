# 双击运行（不弹黑色命令行窗口）。第一次运行会自动安装需要的组件。
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gamemicdj.bootstrap import ensure_deps  # noqa: E402

ensure_deps()

from gamemicdj.app import main  # noqa: E402

main()
