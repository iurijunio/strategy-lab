from pathlib import Path

DEFAULTS_DIR = Path("configs") / "defaults"
CONFIGS_DIR = Path("configs")


def project_root() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / DEFAULTS_DIR).is_dir():
            return parent
    raise RuntimeError("Project root containing configs/defaults was not found.")


def factory_path(root: Path, name: str) -> Path:
    return root / DEFAULTS_DIR / f"{name}.json"


def user_path(root: Path, name: str) -> Path:
    return root / CONFIGS_DIR / f"{name}.json"
