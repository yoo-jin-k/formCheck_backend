"""HTTP 앱을 구성합니다.

설정과 DB 엔진을 주입받아 테스트에서 별도 DB로 같은 앱을 실행할 수 있게 합니다.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine, text

from formcheck.api.deps import DbDep, LoginGuard, RateLimiter
from formcheck.api.errors import install_error_handlers
from formcheck.api.middleware import BodySizeLimit, SecurityHeaders
from formcheck.api.routes import auth, exercises, routines, workouts
from formcheck.config import Config
from formcheck.db import create_db_engine, create_session_factory

# 기록 한 건은 이벤트가 많아도 수백 KB 이내입니다. 1MB를 넘는 본문은 거부합니다.
MAX_BODY_BYTES = 1024 * 1024


def create_app(config: Config, engine: Engine | None = None) -> FastAPI:
    owns_engine = engine is None
    engine = engine or create_db_engine(config.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        # 직접 만든 엔진만 정리합니다. 테스트가 넘긴 엔진은 테스트가 정리합니다.
        if owns_engine:
            engine.dispose()

    # API 문서(/docs, /openapi.json)는 개발 중에만 엽니다. 앱의 요청 타입은 이 명세에서 생성할 수 있습니다.
    docs = not config.production
    app = FastAPI(
        title="FormCheck API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.config = config
    app.state.session_factory = create_session_factory(engine)
    app.state.auth_limiter = RateLimiter(config.auth_rate_limit)
    app.state.login_guard = LoginGuard(config.login_lock, app.state.session_factory, config.jwt_secret)

    # 나중에 추가한 미들웨어가 바깥쪽에서 먼저 실행됩니다. 보안 헤더는 413과 CORS 사전 요청 응답에도 붙습니다.
    app.add_middleware(BodySizeLimit, max_bytes=MAX_BODY_BYTES)
    # 등록된 웹 주소에서만 브라우저 요청을 허용합니다. 앱은 Origin 헤더를 보내지 않으므로 이 설정의 영향을 받지 않습니다.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["authorization", "content-type", "x-client-type"],
    )
    app.add_middleware(SecurityHeaders, https=config.cookie_secure)
    install_error_handlers(app)

    @app.get("/health")
    def health(db: DbDep):
        db.execute(text("SELECT 1"))
        return {"status": "ok"}

    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(exercises.router, prefix="/api/v1")
    app.include_router(workouts.router, prefix="/api/v1")
    app.include_router(routines.router, prefix="/api/v1")
    return app
