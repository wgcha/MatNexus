"""matfit(`wgcha/pkg_matfit`)의 계산을 **글자 그대로** 가져온다(ADR 0110).

    python scripts/vendor_matfit.py <pkg_matfit 작업 폴더>

계산 절차는 matfit 이 정본이다. 여기서는 화면(`ui`)과 그 자료만 빼고 통째로 복사하고, 어느
커밋이었는지와 파일 지문을 `vendor/matfit/SOURCE.json` 에 적는다. **복사본을 고치지 않는다** —
`tests/unit/test_matfit_engine.py` 가 지문으로 막는다. 고칠 것은 matfit 에서 고치고 다시
가져온다.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _console import survive_cp949
from matcore.inverse.engine import ENGINE_DIR, fingerprint

survive_cp949()

#: 화면과 그 자료. 계산은 이것을 부르지 않는다.
LEFT_OUT = ("ui", "resources/icons", "resources/help")


def main(repo: Path) -> None:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
        ).stdout.strip()

    if git("status", "--porcelain"):
        raise SystemExit("matfit 작업 폴더에 커밋하지 않은 변경이 있습니다.")
    source = repo / "src" / "ap_pkg_matfit"
    target = ENGINE_DIR / "ap_pkg_matfit"
    if target.exists():
        shutil.rmtree(target)
    for path in sorted(source.rglob("*")):
        name = path.relative_to(source).as_posix()
        if path.is_dir() or "__pycache__" in path.parts:
            continue
        if any(name == one or name.startswith(f"{one}/") for one in LEFT_OUT):
            continue
        copy = target / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(path.read_bytes())
    batch = ENGINE_DIR / "dyna" / "run_lsdyna_mpp.bat"
    batch.parent.mkdir(parents=True, exist_ok=True)
    batch.write_bytes((repo / "dyna" / batch.name).read_bytes())
    version = re.search(
        r'__version__ = "([^"]+)"', (source / "__init__.py").read_text(encoding="utf-8")
    )
    if version is None:
        raise SystemExit("matfit 버전을 읽지 못했습니다.")
    facts = {
        "repository": "wgcha/pkg_matfit",
        "commit": git("rev-parse", "HEAD"),
        "version": version.group(1),
        "left_out": list(LEFT_OUT),
        "fingerprint": fingerprint(),
    }
    (ENGINE_DIR / "SOURCE.json").write_bytes(
        (json.dumps(facts, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )
    print(f"matfit {facts['version']} ({facts['commit'][:7]}) 을 가져왔습니다.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]).resolve())
