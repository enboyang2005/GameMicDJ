from .bootstrap import ensure_deps

ensure_deps()

from .app import main  # noqa: E402

main()
