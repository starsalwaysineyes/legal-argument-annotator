.PHONY: up down build logs ps reset seed test package ci-check

up:
	@[ -f .env ] || cp .env.example .env
	docker compose up -d --build

down:
	docker compose down

build:
	docker compose build

logs:
	docker compose logs -f --tail=100

ps:
	docker compose ps

reset:
	docker compose down -v
	@[ -f .env ] || cp .env.example .env
	docker compose up -d --build

seed:
	docker compose exec web python scripts/seed_demo.py

test:
	uv run --no-project --with pytest --with requests pytest -v

test-unit:
	uv run --no-project --with pytest pytest -v tests/test_domain_purity.py tests/test_domain_algorithms.py tests/test_prop_submission.py

test-e2e:
	BASE_URL=$${BASE_URL:-http://127.0.0.1:8080} uv run --no-project --with pytest --with requests pytest -v tests/test_api_e2e.py

package:
	bash scripts/package_submit.sh
