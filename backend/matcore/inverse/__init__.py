"""역공학 절차 — **시험 곡선에서 물성을 되짚어 추정하는 계산.**

재료 물성 쪽의 처리는 손계산 수준(식 하나로 나오는 값)까지만 한다. 계산 모델을 세우고 그 답이
잰 곡선과 맞을 때까지 물성을 바꾸는 일은 여기 모아, 복합 물성 「역공학 실행」 화면 하나에서
돌린다(2026-12-31, ADR 0110). 단일 재료 시편도 층이 하나인 구성으로 같은 길을 탄다.

등록은 묶음 그대로다(`registry.register(kind="grouping")`) — 시험 여럿을 받아 값 한 벌을 내는
모양이 같다. `place=PLACE` 를 적으면 재료 화면의 묶음 목록에서 빠지고 역공학 화면에 선다.

절차는 이름과 판(`bending.3point.plastic@1`)으로 부른다. 계산 파일은 MatNexus 의 자료형을
모르게 따로 둔다 — pkg_matfit 과 같은 값을 내는지를 기준 데이터(`tests/data/inverse`)로 견준다.
"""

from __future__ import annotations

from matcore.registry import Plugin

#: 등록의 `place` 에 적는 값. 안 적은 묶음은 재료 화면의 것이다.
PLACE = "inverse"


def is_inverse(plugin: Plugin) -> bool:
    """역공학 화면에서 돌리는 절차인가."""
    return plugin.meta.get("place") == PLACE


def load_builtin() -> None:
    """내장 절차를 등록한다."""
    from matcore.inverse import bending  # noqa: F401
