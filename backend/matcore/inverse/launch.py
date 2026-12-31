"""LS-DYNA 를 어떤 명령으로 띄우는가 — 실행 파일 · MPI · 코어 수에서 명령 한 줄을 만든다.

MPP 실행 파일은 **빌드된 MPI 로만** 돈다. 파일 이름이 그 MPI 를 말한다(`…_impi2019.exe` 는
Intel MPI, `…_msmpi.exe` 는 Microsoft MPI). 섞은 것은 돌리기 전에 이름만 보고 말한다.
"""

from __future__ import annotations

import os
import re
from pathlib import Path, PureWindowsPath

MPI_LABEL = {"impi": "Intel MPI", "msmpi": "Microsoft MPI"}


def _name(path: str) -> str:
    # 윈도우 경로를 리눅스의 시험에서도 같게 읽는다.
    return PureWindowsPath(path).name.lower()


def mpi_of_solver(executable: str) -> str | None:
    """실행 파일이 어느 MPI 로 빌드됐나. 이름으로 모르면 `None`."""
    name = _name(executable)
    if "msmpi" in name:
        return "msmpi"
    return "impi" if "impi" in name else None


def mpi_of_launcher(mpiexec: str) -> str | None:
    """`mpiexec` 가 어느 MPI 의 것인가. 경로로 모르면 `None`."""
    path = mpiexec.lower().replace("_", " ")
    if "microsoft mpi" in path or "msmpi" in path:
        return "msmpi"
    return "impi" if "intel" in path or "impi" in path else None


def is_mpp(executable: str) -> bool:
    return "mpp" in _name(executable)


def is_single(executable: str) -> bool:
    """단정밀도 실행 파일인가(`ls-dyna_mpp_s_…`)."""
    return re.search(r"_(?:mpp|smp)_s(?:_|\.|$)", _name(executable)) is not None


def problem(executable: str, mpiexec: str) -> str | None:
    """이대로는 못 도는 까닭. 돌 수 있으면 `None`."""
    if not Path(executable).is_file():
        return f"LS-DYNA 실행 파일이 없습니다: {executable}"
    if not is_mpp(executable):
        return None
    built = mpi_of_solver(executable)
    if not mpiexec:
        need = MPI_LABEL.get(built or "", "그 파일이 빌드된 MPI")
        return f"MPP 실행 파일에는 mpiexec 경로가 필요합니다 — {need} 의 것이어야 합니다."
    if not Path(mpiexec).is_file():
        return f"mpiexec 가 없습니다: {mpiexec}"
    given = mpi_of_launcher(mpiexec)
    if built and given and built != given:
        return (
            f"LS-DYNA 실행 파일은 {MPI_LABEL[built]} 용인데 mpiexec 는 {MPI_LABEL[given]} "
            "의 것입니다 — 둘을 맞춰야 합니다."
        )
    return None


def command(executable: str, mpiexec: str) -> list[str]:
    """matfit 이 부르는 명령. `{…}` 는 matfit 이 해석마다 채운다."""
    if not is_mpp(executable):
        return [executable, "i={input}", "ncpu={ncpu}", "memory={memory}"]
    # Microsoft MPI 는 호스트를 안 적으면 이 PC 에서만 돈다. 코어 고정(affinity)은 걸지
    # 않는다 — 해석 둘을 함께 돌리면 같은 코어에 묶인다.
    local = ["-localonly"] if mpi_of_solver(executable) == "impi" else []
    return [mpiexec, *local, "-n", "{ncpu}", executable, "i={input}", "memory={memory}"]


def library_folders(mpiexec: str) -> list[str]:
    """실행 파일이 찾을 MPI 라이브러리 자리. Intel MPI 는 설치만으로 PATH 에 안 들어간다."""
    if mpi_of_launcher(mpiexec) != "impi":
        return []
    folder = Path(mpiexec).parent
    around = (
        folder,
        folder / "release",
        folder / "libfabric",
        folder.parent / "libfabric" / "bin",
    )
    return [str(one) for one in around if one.is_dir()]


def add_to_path(folders: list[str]) -> None:
    now = os.environ.get("PATH", "").split(os.pathsep)
    os.environ["PATH"] = os.pathsep.join([*(one for one in folders if one not in now), *now])
