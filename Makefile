.PHONY: help install up down reset-db rev migrate downgrade fmt check backend frontend eval

help:
	@echo "AI 首席幕僚 · Makefile 指令清单"
	@echo "  make install          安装前后端全部依赖"
	@echo "  make up               启动 Docker 中间件 (pgvector + redis + minio)"
	@echo "  make down             停止 Docker 中间件"
	@echo "  make reset-db         清空数据卷并重建 Docker 中间件"
	@echo "  make rev m=xxx        生成 Alembic 增量迁移脚本"
	@echo "  make migrate          执行 alembic upgrade head"
	@echo "  make downgrade        回滚上一版迁移"
	@echo "  make fmt              自动格式化后端代码"
	@echo "  make check            一键全量检查 (ruff + mypy + pytest + tsc)"
	@echo "  make backend          启动 FastAPI 开发服务 (8000)"
	@echo "  make frontend         启动 PWA 开发服务 (5173)"
	@echo "  make eval             运行 V0 基线 30 条评测"

install:
	cd backend && uv sync --dev
	cd frontend && npm install

up:
	docker compose up -d && docker compose ps

down:
	docker compose down

reset-db:
	docker compose down -v && docker compose up -d && docker compose ps

rev:
	cd backend && uv run python -c "import pathlib, sys; m = sys.argv[1].strip(); assert m, '请传入迁移名，例如: make rev m=v0_initial_events'; pathlib.Path('alembic/versions').mkdir(parents=True, exist_ok=True)" "$(m)" && uv run alembic revision --autogenerate -m "$(m)"

migrate:
	cd backend && uv run alembic upgrade head

downgrade:
	cd backend && uv run alembic downgrade -1

fmt:
	cd backend && uv run ruff check --fix . && uv run ruff format .

check:
	cd backend && uv run ruff check .
	cd backend && uv run mypy app
	cd backend && uv run pytest
	cd frontend && npx tsc --noEmit

backend:
	cd backend && uv run uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

eval:
	cd backend && uv run python eval/run_v0_eval.py
eval-v1a:
	cd backend && uv run python eval/run_v1a_eval.py
eval-v1b:
	cd backend && uv run python eval/run_v1b_eval.py
eval-v2a:
	cd backend && uv run python eval/run_v2a_eval.py
eval-v3:
	cd backend && uv run python eval/run_v3_eval.py