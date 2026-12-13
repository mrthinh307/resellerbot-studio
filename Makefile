.DEFAULT_GOAL := help
MAKEFLAGS += --no-builtin-rules

BACKEND := apps/platform-backend
WEB := apps/admin-web
PORT ?= 3000

ifeq ($(OS),Windows_NT)
VENV_PYTHON := .venv/Scripts/python.exe
PYTHON_BOOTSTRAP := py -3.13
NPM := npm.cmd
else
VENV_PYTHON := .venv/bin/python
PYTHON_BOOTSTRAP := python3.13
NPM := npm
endif

PYTHON := "$(VENV_PYTHON)" -X utf8

.PHONY: help setup bot api web test check build

help:
	@echo make -f Makefile setup - Install Python and Admin Web dependencies
	@echo make -f Makefile bot   - Run the Telegram bot
	@echo make -f Makefile api   - Run the Admin Web API
	@echo make -f Makefile web   - Run the Admin Web dev server
	@echo make -f Makefile test  - Run Python tests
	@echo make -f Makefile check - Run Python tests, Ruff, and Admin Web lint
	@echo make -f Makefile build - Build Admin Web

$(VENV_PYTHON):
	$(PYTHON_BOOTSTRAP) -m venv .venv

setup: $(VENV_PYTHON)
	$(PYTHON) -m pip install -e "./$(BACKEND)" -r "$(BACKEND)/requirements-dev.txt"
	$(NPM) --prefix "$(WEB)" ci

bot:
	$(PYTHON) -m telebot_studio

api:
	$(PYTHON) -m uvicorn telebot_studio.admin_api.app:create_default_app --factory --host 127.0.0.1 --port 8000 --reload --reload-dir "$(BACKEND)/src" --no-access-log

web:
	$(NPM) --prefix "$(WEB)" run dev -- --hostname 127.0.0.1 --port $(PORT)

test:
	$(PYTHON) -m unittest discover -s "$(BACKEND)/tests"

check: test
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .
	$(NPM) --prefix "$(WEB)" run lint

build:
	$(NPM) --prefix "$(WEB)" run build
