"""서버를 시작합니다. .env를 읽은 뒤 설정을 검증하고 uvicorn으로 실행합니다.

종료 신호(Ctrl+C, SIGTERM)를 받으면 uvicorn이 새 요청을 멈추고 처리 중인 요청을 마친 뒤 DB 연결을 정리합니다.
"""

import argparse
import logging
import os

import uvicorn
from dotenv import load_dotenv

from formcheck.api.app import create_app
from formcheck.config import load_config


def app_factory():
    """uvicorn이 코드 변경 감지로 다시 시작할 때마다 호출하는 앱 생성 함수입니다."""
    load_dotenv()
    return create_app(load_config())


def main() -> None:
    parser = argparse.ArgumentParser(description="FormCheck API 서버")
    parser.add_argument("--reload", action="store_true", help="코드가 바뀌면 다시 시작합니다(개발용).")
    args = parser.parse_args()

    load_dotenv()
    config = load_config()
    logging.basicConfig(level=logging.INFO)
    print(f"FormCheck API 실행 중: http://localhost:{config.port}", flush=True)
    uvicorn.run(
        "formcheck.api.server:app_factory",
        factory=True,
        # 로컬에서는 이 PC에서만 접속할 수 있게 합니다. 컨테이너로 배포할 때는 HOST=0.0.0.0을 지정합니다.
        host=os.environ.get("HOST", "127.0.0.1"),
        port=config.port,
        reload=args.reload,
        reload_dirs=["formcheck"] if args.reload else None,
        # 프록시 뒤에서는 X-Forwarded-For의 실제 클라이언트 IP로 요청 제한을 적용합니다.
        proxy_headers=config.trust_proxy,
        forwarded_allow_ips="*" if config.trust_proxy else None,
        server_header=False,
    )


if __name__ == "__main__":
    main()
