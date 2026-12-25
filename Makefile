# 자주 쓰는 실행 명령입니다. 예: make start-local
# 이 PC의 기본 Docker 연결 대상이 Docker Desktop이 아니면 DOCKER_CONTEXT=desktop-linux를 붙여 실행합니다.
.PHONY: start-local start-phone dev start db-up db-down migrate migrate-down seed-dev cleanup test

# DB 실행 → 마이그레이션 → 개발 서버(코드가 바뀌면 다시 시작)
start-local: db-up migrate dev

# 아이폰 앱에서 접속해 볼 때 씁니다. 같은 와이파이의 다른 기기도 접속할 수 있으므로 믿을 수 있는 와이파이에서만 켭니다.
start-phone: db-up migrate
	HOST=0.0.0.0 uv run formcheck-api --reload

dev:
	uv run formcheck-api --reload

start:
	uv run formcheck-api

db-up:
	docker compose up -d --wait db

db-down:
	docker compose down

migrate:
	uv run formcheck-migrate

# 마지막 마이그레이션 한 단계를 되돌립니다. 로컬 DB에서만 사용합니다.
migrate-down:
	uv run formcheck-migrate down

# .env의 DEV_SEED_USERNAME, DEV_SEED_PASSWORD로 로컬 테스트 계정을 관리자(admin)로 만듭니다. 운영 DB에는 쓰지 않습니다.
seed-dev:
	uv run formcheck-seed-dev

# 만료된 로그인 토큰, 지난 로그인 실패 횟수, 1년이 지난 보안 기록, 지운 지 30일이 지난 운동 기록을 지웁니다. 배포한 서버에서는 하루 한 번 실행합니다.
cleanup:
	uv run formcheck-cleanup

# 테스트는 TEST_DATABASE_URL의 테스트 전용 DB를 비우고 실행합니다. DB가 켜져 있어야 합니다.
test:
	uv run pytest
