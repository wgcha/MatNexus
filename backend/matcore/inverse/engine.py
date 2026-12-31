"""matfit 사본이 어디 있고 어느 판인가.

**사본을 고치지 않는다.** 계산 절차를 두 프로그램이 같이 쓰기로 했으므로(ADR 0110), 여기서
한 줄이라도 고치면 같은 시편에서 두 값이 나온다. `fingerprint` 를 시험이 견준다.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

#: `python scripts/vendor_matfit.py <pkg_matfit 폴더>` 가 채우는 자리.
ENGINE_DIR = Path(__file__).resolve().parents[2] / "vendor" / "matfit"
SOURCE_FILE = ENGINE_DIR / "SOURCE.json"


def fingerprint() -> str:
    """사본 전체의 지문 — 파일 이름과 내용."""
    digest = hashlib.sha256()
    for path in sorted(ENGINE_DIR.rglob("*"), key=lambda one: one.as_posix()):
        if path.is_dir() or path == SOURCE_FILE or "__pycache__" in path.parts:
            continue
        digest.update(path.relative_to(ENGINE_DIR).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def source() -> dict[str, Any]:
    """어느 커밋의 사본인가 — `{repository, commit, version, …}`."""
    facts: dict[str, Any] = json.loads(SOURCE_FILE.read_text(encoding="utf-8"))
    return facts


def attach() -> None:
    """이 프로세스가 사본을 import 할 수 있게 한다. **역공학 워커만 부른다** — API 프로세스에
    올리면 모듈 수백 개가 요청을 받는 자리에 얹힌다."""
    folder = str(ENGINE_DIR)
    if folder not in sys.path:
        sys.path.insert(0, folder)
