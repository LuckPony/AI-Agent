.PHONY: help install up down up-all down-all reset-db rev migrate downgrade fmt check backend frontend worker mcp-calendar mcp-knowledge mcp-workspace mcp-device deploy-certs deploy-backend deploy-frontend deploy-exe eval eval-v1a eval-v1b eval-v2a eval-v3 eval-v3a eval-v3b eval-v3c eval-v4

help:
	@echo "AI 首席幕僚 · Makefile 指令清单"
	@echo "  make install          安装前后端全部依赖"
	@echo "  make up               启动开发中间件 (pgvector + redis + minio)"
	@echo "  make down             停止开发中间件"
	@echo "  make up-all           一键构建并启动全栈容器 (含4个独立MCP + Worker + Nginx前端:8080)"
	@echo "  make down-all         停止全栈容器"
	@echo "  make reset-db         清空数据卷并重建中间件"
	@echo "  make rev m=xxx        生成 Alembic 增量迁移脚本"
	@echo "  make migrate          执行 alembic upgrade head"
	@echo "  make downgrade        回滚上一版迁移"
	@echo "  make fmt              自动格式化后端代码"
	@echo "  make check            一键全量检查 (ruff + mypy + pytest + tsc)"
	@echo "  make backend          启动 FastAPI 主服务 (8000, 支持 Ctrl+C 2秒内优雅退出)"
	@echo "  make frontend         启动 PWA 开发服务 (5173)"
	@echo "  make mcp-calendar     启动独立 calendar-ledger-mcp (8001)"
	@echo "  make mcp-knowledge    启动独立 knowledge-mcp (8002)"
	@echo "  make mcp-workspace    启动独立 workspace-mcp (8003)"
	@echo "  make mcp-device       启动独立 device-probe-mcp (8004)"
	@echo "  make worker           启动 ARQ 异步语音转写 Worker"
	@echo "  make deploy-certs     上传并配置 assistance.mianba.vip SSL 证书 (106)"
	@echo "  make deploy-backend   一键部署后端到 103.236.92.40:37777"
	@echo "  make deploy-frontend  一键构建并部署前端与 Nginx/隧道到 106.14.143.151"
	@echo "  make deploy-exe       同步最新 chief-agent.exe 到 106 /download/ 静态直链目录（绕开SSH隧道）"
	@echo "  make eval-v4          运行 V4 全新 34 项定向强化终验评测"

install:
	cd backend && uv sync --dev
	cd frontend && npm install

up:
	docker compose up -d && docker compose ps

down:
	docker compose down

up-all:
	docker compose --profile fullstack up -d --build && docker compose --profile fullstack ps

down-all:
	docker compose --profile fullstack down

reset-db:
	docker compose down -v && docker compose up -d && docker compose ps

rev:
	cd backend && uv run python -c "import pathlib, sys; m = sys.argv[1].strip(); assert m, '请传入迁移名，例如: make rev m=v4_init'; pathlib.Path('alembic/versions').mkdir(parents=True, exist_ok=True)" "$(m)" && uv run alembic revision --autogenerate -m "$(m)"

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
	cd backend && uv run uvicorn app.main:app --reload --port 8000 --timeout-graceful-shutdown 2

frontend:
	cd frontend && npm run dev

mcp-calendar:
	cd backend && uv run python -m app.mcp_servers.calendar_ledger_mcp

mcp-knowledge:
	cd backend && uv run python -m app.mcp_servers.knowledge_mcp

mcp-workspace:
	cd backend && uv run python -m app.mcp_servers.workspace_mcp

mcp-device:
	cd backend && uv run python -m app.mcp_servers.device_probe_mcp

worker:
	cd backend && uv run arq app.workers.arq_worker.WorkerSettings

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

eval-v3a:
	cd backend && uv run python eval/run_v3a_eval.py

eval-v3b:
	cd backend && uv run python eval/run_v3b_eval.py

eval-v3c:
	cd backend && uv run python eval/run_v3c_eval.py

eval-v4:
	cd backend && uv run python eval/run_v4_eval.py

deploy-certs:
	powershell -ExecutionPolicy Bypass -File deploy/deploy-certs.ps1

deploy-backend:
	powershell -ExecutionPolicy Bypass -File deploy/deploy-backend.ps1

deploy-frontend:
	powershell -ExecutionPolicy Bypass -File deploy/deploy-frontend.ps1

deploy-exe:
	powershell -ExecutionPolicy Bypass -File deploy/deploy-exe.ps1