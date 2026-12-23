"""프로그램이 쓰는 폴더 위치와 설정 파일."""
import json
import os
import shutil
import sys
from pathlib import Path

APP_NAME = "고침 PDF"
VERSION = "1.0"
REPO = "miscellus8/gochim-pdf"
REPO_ID = 1508526371                     # 새 버전을 확인할 저장소. 이름을 바꿔도 달라지지 않는 번호다

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
ASSETS = ROOT / "assets"
_LOCAL = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share")
DATA = _LOCAL / APP_NAME
TEMP = DATA / "work"                     # 편집 중인 문서. 갑자기 꺼져도 남아 있어야 하므로 윈도우가 비우는 임시 폴더를 쓰지 않는다


def data_file(name):
    DATA.mkdir(parents=True, exist_ok=True)
    return DATA / name


def adopt():
    """예전 이름으로 쓰던 설정·서명·최근 문서를 이어받는다."""
    old = next((d for d in (_LOCAL / n for n in ("EZ PDF Editor", "PDF Editor")) if d.is_dir()), None)
    if old and not (DATA / "settings.json").exists():
        try:
            if DATA.exists():
                shutil.copytree(old, DATA, dirs_exist_ok=True)
                shutil.rmtree(old, ignore_errors=True)
            else:
                old.rename(DATA)
        except OSError:
            shutil.copytree(old, DATA, dirs_exist_ok=True)


def load_json(name, default):
    try:
        return json.loads(data_file(name).read_text("utf-8"))
    except (OSError, ValueError):
        return default


def save_json(name, value):
    try:
        data_file(name).write_text(json.dumps(value, ensure_ascii=False, indent=1), "utf-8")
    except OSError:
        pass


class Settings:
    """settings.json 한 개로 관리하는 간단한 설정."""

    def __init__(self):
        self._d = load_json("settings.json", {})

    def get(self, key, default=None):
        return self._d.get(key, default)

    def set(self, key, value):
        if self._d.get(key) != value:
            self._d[key] = value
            save_json("settings.json", self._d)


if getattr(sys, "frozen", False):        # 시험이나 도구가 이 파일을 불러올 때 사용자의 설정을 옮기지 않게, 완성된 프로그램에서만 이어받는다
    adopt()
settings = Settings()
