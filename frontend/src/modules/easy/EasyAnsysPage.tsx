/** Ansys 연결 — Mechanical 하나로 Mechanical APDL 과 LS-DYNA 해석을 함께 받는다(ADR 0099). */

import { PluginSetup } from '@/modules/easy/PluginSetup'

export default function EasyAnsysPage() {
  return (
    <PluginSetup
      program="Ansys"
      description="Ansys Mechanical 안에서 재료를 찾아 바디에 바로 등록합니다."
      path="/fitting/plugins/mechanical"
      file="MatNexus_Mechanical.py"
      support="Workbench 의 Mechanical APDL 해석과 LS-DYNA 해석에 등록합니다. 시험판입니다."
      installTitle="Mechanical 에서 열기"
      steps={
        <>
          <li>받은 파일을 지우지 않을 폴더에 둡니다.</li>
          <li>
            Mechanical 에서 <strong>Automation › Scripting</strong> 을 열고, 엔진이 IronPython 인지
            확인합니다.
          </li>
          <li>편집기에서 받은 파일을 열어 실행합니다. 재료를 고르는 창이 뜹니다.</li>
          <li>편집기 도구 모음에서 이 스크립트를 버튼으로 만들어 두면 다음부터 한 번에 엽니다.</li>
        </>
      }
      tokenHint="처음 실행하면 토큰을 묻습니다."
    />
  )
}
