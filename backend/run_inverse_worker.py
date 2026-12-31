"""역공학 워커 기동 진입점 — 3점 굽힘을 해석으로 맞춘다(ADR 0110).

API · 작업 큐 워커와 **별도 프로세스**다. `INVERSE_SOLVER` 를 정하지 않은 서버에서는 떠 있어도
할 일이 없다.
"""

from __future__ import annotations

from app.config import get_settings
from app.logging_setup import setup_logging
from app.modules.composite.worker import main


def run() -> None:
    settings = get_settings()
    setup_logging(settings)
    print(
        f"""
    ================================================================
      MatNexus 역공학 워커
      env      : {settings.app_env}
      solver   : {settings.inverse_solver}
      logs     : {settings.log_dir}
    ================================================================
    """
    )
    main()


if __name__ == "__main__":
    run()
