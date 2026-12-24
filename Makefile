# Trading Agent - Development Makefile

.PHONY: help install dev test lint format clean docker-up docker-down

# Default target
help:
	@echo "Trading Agent - Development Commands"
	@echo ""
	@echo "Setup:"
	@echo "  make install       Install all dependencies (backend + frontend)"
	@echo "  make install-backend   Install backend dependencies"
	@echo "  make install-frontend  Install frontend dependencies"
	@echo ""
	@echo "Development:"
	@echo "  make dev           Start both backend and frontend in dev mode"
	@echo "  make dev-backend   Start backend only"
	@echo "  make dev-frontend  Start frontend only"
	@echo ""
	@echo "Testing & Quality:"
	@echo "  make test          Run all tests"
	@echo "  make test-backend  Run backend tests"
	@echo "  make test-frontend Run frontend tests"
	@echo "  make lint          Run linters"
	@echo "  make format        Format code"
	@echo ""
	@echo "Docker:"
	@echo "  make docker-up     Start all services with docker-compose"
	@echo "  make docker-down   Stop all services"
	@echo "  make docker-logs   View docker logs"
	@echo ""
	@echo "Maintenance:"
	@echo "  make clean         Clean build artifacts"
	@echo "  make db-reset      Reset database"

# Installation
install: install-backend install-frontend

install-backend:
	cd backend && python -m venv venv && . venv/bin/activate && pip install -r requirements.txt -r requirements-dev.txt

install-frontend:
	cd frontend && npm install

# Development
dev:
	@echo "Starting backend and frontend..."
	@make -j2 dev-backend dev-frontend

dev-backend:
	cd backend && . venv/bin/activate && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

dev-frontend:
	cd frontend && npm run dev

# Testing
test: test-backend test-frontend

test-backend:
	cd backend && . venv/bin/activate && pytest -v

test-frontend:
	cd frontend && npm run lint

# Linting
lint:
	cd backend && . venv/bin/activate && flake8 app/ && mypy app/
	cd frontend && npm run lint

# Formatting
format:
	cd backend && . venv/bin/activate && black app/ && isort app/
	cd frontend && npx prettier --write .

# Docker
docker-up:
	docker-compose up -d

docker-down:
	docker-compose down

docker-logs:
	docker-compose logs -f

docker-build:
	docker-compose build

# Database
db-reset:
	rm -f backend/trading_agent.db
	cd backend && . venv/bin/activate && python -c "from app.db import init_db; init_db(); print('Database initialized')"

# Clean
clean:
	rm -rf backend/__pycache__ backend/app/__pycache__ backend/.pytest_cache
	rm -rf frontend/.next frontend/node_modules/.cache
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true

# Production
prod-build:
	docker-compose -f docker-compose.yml build

prod-up:
	docker-compose -f docker-compose.yml up -d

prod-down:
	docker-compose -f docker-compose.yml down