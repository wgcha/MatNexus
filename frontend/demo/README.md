# 데모판 — 서버 없이 눌러 보는 화면

설치 · PostgreSQL · 백엔드 없이 신규 UI 를 눌러 보는 판. 화면 코드는 `src/` 그대로이고, `/api` 로 가는
요청만 브라우저 안의 가짜 서버(`fakeServer.ts`)가 녹화한 응답(`recorded.json.gz`)으로 답한다. 네트워크를
쓰지 않으므로 운영 서버 · DB 와 이어질 길이 없다. 본판 빌드(`npm run build`)와 배포 패키지에는 안 들어간다.

```powershell
cd frontend
npx vite build --config demo/vite.config.ts    # demo/dist/index.html 하나 — 두 번 눌러 연다
npx tsc -p demo/tsconfig.json                  # 형 검사
```

- **되는 것**: 일반 모드 전부, 파일 받기(MID 반영), 여러 재료 한 파일, 카드 요청과 접수함의 상태 옮기기.
  새로고침하면 요청은 처음으로 돌아간다.
- **안 되는 것**: 그 밖의 저장 · 변경, 계정 · 서버 · 사용 현황처럼 녹화하지 않은 관리 화면, 지식 그래프 그림.
- **화면이 부르는 API 가 바뀌면 다시 녹화한다** — `record.mjs` 머리말. 예시 데이터만 든 서버에 대고 돌린다.
  녹화한 것이 그대로 데모 파일에 실린다.
