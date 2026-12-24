/** Abaqus 연결 — 한 꾸러미가 2022 이후의 모든 판에서 돈다(ADR 0100). */

import { PluginSetup } from '@/modules/easy/PluginSetup'

export default function EasyAbaqusPage() {
  return (
    <PluginSetup
      program="Abaqus"
      description="Abaqus/CAE 안에서 재료를 찾아 모델의 Materials 에 바로 등록합니다."
      path="/fitting/plugins/abaqus"
      file="MatNexus_Abaqus.zip"
      support="Abaqus/CAE 2022 이상. 버전과 관계없이 같은 파일을 씁니다. 시험판입니다."
      installTitle="Abaqus/CAE 에 추가"
      steps={
        <>
          <li>
            내 사용자 폴더(<code>{'C:\\Users\\사용자이름'}</code>)에 <strong>abaqus_plugins</strong>{' '}
            폴더가 없으면 만듭니다.
          </li>
          <li>
            받은 파일의 압축을 풀어 나온 <strong>MatNexus</strong> 폴더를 그 안에 통째로 둡니다.
          </li>
          <li>
            Abaqus/CAE 를 다시 켜고 <strong>Plug-ins › MatNexus</strong> 를 누릅니다.
          </li>
        </>
      }
      tokenHint="처음 열면 토큰을 묻습니다."
    />
  )
}
