MatNexus for HyperMesh (시험판)

대상   HyperMesh 2024 이상. 자동 등록 솔버는 Radioss, OptiStruct.

설치
  1. 압축을 풀어 지우지 않을 폴더에 둡니다. 경로에 한글과 공백이 없는 편이 안전합니다.
  2. HyperMesh 에서 File > Extensions > Add Extension 으로 이 폴더를 고르고 스위치를 켭니다.
  3. 리본의 MatNexus > Materials 를 누릅니다.
     리본이 안 보이면 Tcl 스크립트 실행 메뉴로 matnexus.tcl 을 실행합니다. 같은 창이 열립니다.
  4. 설정 창에 MatNexus 의 「CAE 플러그인 › 토큰 발급」 에서 받은 토큰을 붙여 넣습니다.
     이 PC 의 Ansys 나 Abaqus 에서 이미 넣었으면 묻지 않습니다.

사용
  재료나 부품 이름으로 찾기 > 재료 선택 > 받을 파일 확인 > 모델에 등록.
  컴포넌트나 프로퍼티에 지정하는 것은 HyperMesh 에서 평소대로 합니다.

  등록한 재료의 카드가 바뀌면 「모델 재료 확인」 단추에 수가 붙습니다. 누르면 무엇이 바뀌었는지
  보입니다. 모델의 재료는 바뀌지 않으니, 새 값을 쓰려면 다시 등록하세요.

등록되는 내용은 MatNexus 웹에서 받는 파일과 같습니다. 플러그인은 비어 있는 재료 번호를
요청하고, OptiStruct 재료에는 이름을 붙입니다.

서버 주소와 토큰은 %APPDATA%\MatNexus\common.conf 에 평문으로 저장되고, Ansys · Abaqus 플러그인이
함께 씁니다. 읽기 전용 토큰을 쓰세요. 단위계와 사용목적은 hypermesh.conf 에 따로 저장됩니다.
