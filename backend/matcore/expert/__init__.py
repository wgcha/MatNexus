"""재료 전문가 — 재료의 값과 곡선을 보고 **사람이 하던 판단**을 이유와 함께 낸다(ADR 0111).

- `knowledge` — 이름으로 재료 계열을 짚고, 계열의 시작값 · 범위 · 물리 한계를 준다.
  pkg_matfit 의 재료 지식(커밋 eb07723)을 그대로 쓴다(`backend/vendor/matfit`).
- `hardening` — 경화 곡선이 수렴형인지 발산형인지 보고 Swift · Hockett-Sherby 를 고른다.
  pkg_matfit 에는 없던 판정이라 여기서 새로 만들었다.

DB 도 HTTP 도 모른다. 값은 전부 SI 다.
"""
