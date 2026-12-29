/** HyperMesh 연결(ADR 0098). */

import { PluginSetup } from '@/modules/easy/PluginSetup'

export default function EasyHyperMeshPage() {
  return (
    <PluginSetup
      program="HyperMesh"
      description="HyperMesh 안에서 재료를 찾아 모델에 바로 등록합니다."
      path="/fitting/plugins/hypermesh"
      file="MatNexus_HyperMesh.zip"
      support="HyperMesh 2024 이상. Radioss 와 OptiStruct 모델에 등록합니다. 시험판입니다."
      installTitle="HyperMesh 에 추가"
      steps={
        <>
          <li>받은 파일의 압축을 풀어 지우지 않을 폴더에 둡니다.</li>
          <li>
            HyperMesh 에서 <strong>File › Extensions › Add Extension</strong> 을 누르고 압축을 푼{' '}
            <strong>MatNexus</strong> 폴더를 고릅니다.
          </li>
          <li>목록에서 MatNexus 의 스위치를 켭니다.</li>
        </>
      }
      tokenHint="리본의 MatNexus › Materials 를 처음 누르면 토큰을 묻습니다."
    />
  )
}
