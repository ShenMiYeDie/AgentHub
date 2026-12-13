"""Prepare an independent demo repository on a fresh installation."""
from pathlib import Path
import projects

ROOT = Path(__file__).resolve().parent


def bootstrap(root=ROOT):
    demo = root / "demo"
    if not demo.exists():
        projects.create(root, "demo")
    elif projects.repository_kind(demo) != "ready":
        if any(p.name != ".git" for p in demo.iterdir()):
            raise ValueError("demo 已包含文件，未修改。请使用空目录，或先将其初始化为独立的 Git 仓库。")
        projects.initialize(demo)
    (root / "tunnel").mkdir(exist_ok=True)
    return demo


if __name__ == "__main__":
    print("Demo repository ready:", bootstrap())
