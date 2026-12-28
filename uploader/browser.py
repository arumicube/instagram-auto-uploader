"""카드를 찍는 Chromium 띄우기.

Playwright 전용 Chromium이 없는 기기(예: Ubuntu 20.04 arm64)에서는 시스템 Chromium을 쓴다.
순서: 환경변수 UPLOADER_CHROMIUM → Playwright 전용 → 시스템 Chromium(SYSTEM).
snap Chromium은 /tmp 와 숨김 폴더의 파일을 읽지 못하므로, 카드 HTML은 data/tmp 에 둔다 (tempdir).
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SYSTEM = ["/snap/bin/chromium", "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"]


def executable(p: Any) -> str | None:
    """쓸 브라우저 경로. None 이면 Playwright 기본값 (없으면 원래의 설치 안내 오류가 난다)."""
    if os.getenv("UPLOADER_CHROMIUM"):
        return os.environ["UPLOADER_CHROMIUM"]
    try:
        if Path(p.chromium.executable_path).exists():
            return None
    except Exception:  # noqa: BLE001 — 지원하지 않는 운영체제면 경로를 못 구할 수 있다
        pass
    return next((x for x in SYSTEM if Path(x).exists()), None)


def launch(p: Any, **kw: Any) -> Any:
    exe = executable(p)
    return p.chromium.launch(**({"executable_path": exe} if exe else {}), **kw)


def tempdir() -> tempfile.TemporaryDirectory:
    base = ROOT / "data" / "tmp"
    base.mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(dir=base)
