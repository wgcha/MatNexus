# 솔버마다 HyperMesh 가 해석 파일을 읽는 명령의 인자. `*feinputwithdata2` 의 리더 이름과 옵션 목록.
#
# 가져오기가 안 되면: 같은 파일을 HyperMesh 의 파일 > 가져오기로 한 번 읽은 뒤, HyperMesh 가
# 적은 command.tcl 에서 `*createstringarray` 와 `*feinputwithdata2` 두 줄을 찾아 그 값으로
# 여기를 고친다. 형식을 바꾸는 곳이 아니다 - 파일 내용은 MatNexus 가 내보낸 그대로다.
#
#   솔버   {리더 {옵션 ...}}

# HyperMesh 2021 의 기록에서 확인한 값.
set optistruct [list {#optistruct\optistruct} [list "OptiStruct " " " "ANSA " "PATRAN " \
    "EXPAND_IDS_FOR_FORMULA_SETS " "ASSIGNPROP_BYHMCOMMENTS" "IMPORT_MATERIAL_METADATA"]]

# 문서로 확인하지 못한 값 - 사내 첫 시험에서 확인한다.
set openradioss [list {#radioss\radiossblk} [list "Radioss " " "]]
