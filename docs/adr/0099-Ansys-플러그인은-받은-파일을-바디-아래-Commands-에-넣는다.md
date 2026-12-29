# 0099. Ansys 플러그인은 받은 파일을 바디 아래 Commands 에 넣는다

날짜: 2026-12-24
상태: 제안(사내 시험 전)
관련: [ADR 0098](0098-HyperMesh-플러그인은-서버가-낸-파일을-그대로-가져온다.md) · [ADR 0036](0036-나가는-숫자의-기본-단위계는-mm-N-tonne.md)

## 배경

HyperMesh 와 같은 일을 Ansys Mechanical 과 Workbench LS-DYNA 에서도 하려 한다. 조건도 같다 — MatNexus 가 추출하는
형식과 플러그인이 넣는 것이 달라서는 안 된다. Mechanical 의 재료는 Engineering Data(MatML)로 관리되는데 우리가 내는
것은 APDL 명령(`.mac`)과 LS-DYNA 키워드(`.k`)다.

## 결정

1. **내보낸 파일을 고른 바디 아래 Commands(LS-DYNA 는 Keyword Snippet)에 넣는다.** 두 솔버 모두 그 자리의 재료 명령이
   Engineering Data 의 값보다 뒤에 온다.
2. **고치는 것은 그 자리에 들어가려면 꼭 바꿔야 하는 줄뿐이다.**
   - APDL: `MNX_MAT = <번호>` 한 줄을 `MNX_MAT = matid` 로.
   - LS-DYNA: `*KEYWORD` · `*END` 를 빼고, 머리 주석을 첫 키워드 아래로. `*END` 가 남으면 나머지 입력이 버려지고, 첫 줄은
     키워드여야 한다(LS-DYNA User's Guide). MID 는 Workbench 가 `*PART` 에 맞춰 바꾸고 나머지는 글자 그대로 나간다
     (Workbench LS-DYNA Supported Keywords).
3. **단위계는 모델에서 읽는다.** Commands 의 숫자는 환산되지 않는다. 맞는 단위계가 없으면 등록을 막고, 읽지 못하면 사람이
   고르고 경고한다.
4. **온도가 든 APDL 카드는 모델의 온도 단위가 Kelvin 일 때만 넣는다.** 우리 파일은 절대온도라 섭씨 모델에서는 273 이 어긋난다.
5. **LS-DYNA 번호는 90001 부터, 바디마다 다르게.** 곡선 번호가 재료 번호에서 나오는데 Workbench 는 곡선을 1 부터 매긴다.
6. **넣은 글을 되읽어 다르면 지우고 멈춘다.** 전에 넣은 MatNexus 재료는 지우지 않고 끈다(Suppress).
7. **스크립트 파일 하나로 준다.** Mechanical 의 Scripting 창에서 열어 실행하고 버튼으로 만든다. 창은 떠 있는 동안
   Mechanical 을 멈추므로 바디는 창 안의 목록에서 고른다. 받는 파일은 ASCII 다 — 편집기가 어느 인코딩으로 읽을지 모른다.

## 대안

- **Engineering Data 에 넣기(MatML)** — 재료 목록에 남아 가장 자연스럽다. 그러나 새 형식을 하나 더 만들어야 하고, Workbench 에서
  연 Mechanical 은 재료 파일을 직접 들이지 못한다고 도움말이 적는다(Mechanical User's Guide, Import Materials). 속도별 표처럼
  `.k` 가 이미 싣는 것을 못 싣는 카드도 생긴다.
- **ACT 확장(xml + 폴더)** — 스크립트 확장은 ACT 라이선스가 있어야 확장 관리자에 보인다(ACT Developer's Guide).
- **LS-PrePost 플러그인** — 웹에서 받은 `.k` 를 그대로 열 수 있어 뒤로 미룬다.

## 결과

- 새 API 하나: `GET /fitting/plugins/mechanical`. 마이그레이션은 없다.
- 재료가 Engineering Data 목록에는 안 보인다. 바디 아래 「MatNexus …」 로 보인다.
- APDL 에서 카드에 없는 물성은 바디에 지정된 재료의 값이 남는다. 창이 그렇게 알린다.
- 진짜 Mechanical 에서는 아직 안 돌려 봤다. 솔버 이름(`SolverName`) · 단위계 이름 · LS-DYNA 해석 설정의 「Unit System」 칸은
  추정이 섞여 있다. 못 읽으면 사람이 고르게 된다.
