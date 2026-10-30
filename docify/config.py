"""Load local development settings once at server startup, without logging secrets."""
from pathlib import Path

from dotenv import load_dotenv


def load_configuration(env_file: Path | None = None) -> bool:
    """Prefer cwd/.env, then a source checkout's .env; exported values win.

    An explicit path is useful for testing. Do not search unrelated parent
    directories or interpolate dollar signs inside database credentials.
    """
    if env_file is not None:
        candidates = [Path(env_file)]
    else:
        candidates = [Path.cwd() / ".env"]
        root = Path(__file__).resolve().parents[1]
        if (root / "pyproject.toml").is_file():
            candidates.append(root / ".env")
    for candidate in candidates:
        if candidate.is_file():
            return load_dotenv(candidate, override=False, interpolate=False, encoding="utf-8-sig")
    return False
