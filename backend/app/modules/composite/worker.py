"""역공학 워커 — 해석만 돈다(`run_inverse_worker.py`).

작업 큐의 워커(`app.jobs.worker`)와 따로 두는 까닭: 한 건이 몇 시간이다. 그 워커는 한 번에
하나를 돌고 5분 넘은 작업을 멈춘 것으로 보아 되살리므로, 거기 태우면 그동안 파싱 · 처리 ·
알림이 멈추고 같은 해석이 겹쳐 돈다.

**한 번에 한 건**이다. 라이선스 코어 수가 정해져 있고, 한 건 안에서 해석 여럿을 이미 나란히
돈다.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import time
from types import FrameType

from sqlalchemy.orm import Session

import app.all_models  # noqa: F401  — 모델을 전부 메타데이터에 올린다(`app.jobs.worker` 와 같은 이유)
from app.database import SessionLocal
from app.modules.composite import services
from app.modules.composite.models import InverseRun
from matcore.inverse.three_point import InverseError

logger = logging.getLogger(__name__)

POLL_SECONDS = 5
#: 프로세스가 통째로 죽으면 실패를 적을 자리가 없다 — 이만큼 되살린 것은 그만둔다.
MAX_CRASHES = 10

_stop = False


def _request_stop(signum: int, frame: FrameType | None) -> None:
    """기다리는 중이면 멈춘다. **도는 중이면 곧바로 끝낸다** — 끝까지 기다리면 몇 시간이고,
    다시 켜면 끝난 해석을 건너뛰고 이어서 돈다."""
    global _stop
    if _stop:
        raise SystemExit(0)
    _stop = True
    logger.info("종료 신호(%s)를 받았습니다.", signum)
    raise KeyboardInterrupt


def run_once(session: Session | None = None) -> bool:
    """한 건을 처리한다. 처리했으면 True."""
    db = session or SessionLocal()
    try:
        item = services.claim_next(db, worker_id=f"{socket.gethostname()}:{os.getpid()}")
        if item is None:
            return False
        item_id = item.id
        if item.cancel_requested:
            services.fail(db, item, "사람이 멈췄습니다.", final=True)
            return True
        if item.attempts > MAX_CRASHES:
            services.fail(db, item, "워커가 되풀이해 멈춰 그만뒀습니다.", final=True)
            return True
        logger.info("역공학 시작 %s (시도 %s)", item_id, item.attempts)
        try:
            services.execute(db, item)
        except Exception as exc:  # 어떤 실패도 워커를 죽이지 않는다
            db.rollback()
            logger.exception("역공학 실패 %s", item_id)
            again = db.get(InverseRun, item_id, populate_existing=True)
            if again is not None:  # 도는 동안 시험을 지웠으면 기록도 없다
                services.fail(
                    db,
                    again,
                    str(exc) or type(exc).__name__,
                    final=isinstance(exc, InverseError),
                )
        else:
            logger.info("역공학 끝 %s (%s)", item_id, item.status)
        return True
    finally:
        if session is None:
            db.close()


def main() -> None:
    signal.signal(signal.SIGINT, _request_stop)
    signal.signal(signal.SIGTERM, _request_stop)
    logger.info("역공학 워커 시작 — %s", services.solver_problem() or "해석 준비됨")
    try:
        while not _stop:
            try:
                worked = run_once()
            except Exception:
                logger.exception("역공학 워커가 DB 를 읽지 못했습니다. 다시 시도합니다.")
                worked = False
            if not worked:
                time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        pass
    logger.info("역공학 워커를 멈췄습니다.")
