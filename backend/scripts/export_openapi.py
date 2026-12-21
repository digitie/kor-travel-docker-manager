"""앱 수명 주기·실제 설정 없이 OpenAPI 계약을 내보낸다."""

import os
import sys
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    # 이 프로세스는 내보내기 전용이다. 서버·테스트 프로세스에서는 실행하지 않는다.
    sys.path.insert(0, str(ROOT / "src"))
    from kor_travel_docker_manager.services._common.openapi import openapi_cli

    # 설정이 모듈 import 때 고정되므로 별도 CLI 프로세스에서 빈 작업 폴더를 쓴다.
    with TemporaryDirectory() as directory, chdir(directory):
        os.environ.clear()
        os.environ["KOR_TRAVEL_DOCKER_MANAGER_ENV_FILE"] = str(Path(directory) / ".env")
        from kor_travel_docker_manager.main import app

        # safe_validation_errors가 반환하는 공개 필드만 계약에 남긴다.
        schema = app.openapi()
        models = schema["components"]["schemas"]
        fields = models["ValidationError"]["properties"]
        for private in ("input", "ctx", "url"):
            fields.pop(private, None)
        return openapi_cli(lambda: schema, ROOT / "openapi.json")


if __name__ == "__main__":
    raise SystemExit(main())
