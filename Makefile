SHELL = /bin/bash

ifndef VIRTUAL_ENV
WITH_VENV := uv run
else
WITH_VENV :=
endif
PYTHON := $(WITH_VENV) python

UNAME := $(shell uname -s)
ifeq ($(UNAME),Linux)
    date = date
endif
ifeq ($(UNAME),Darwin)
    # brew install coreutils
    date = gdate
endif

export PYTHONPATH := $(shell pwd)

.DEFAULT_GOAL := test

# FORCE make the target always run, https://www.gnu.org/software/make/manual/html_node/Force-Targets.html
FORCE:

#-------------------------------------------------------------------------------
SUNDAY := $(shell $(date) -d "next sunday" +"%Y-%m-%d")

OPT := -v 1

#-------------------------------------------------------------------------------
# online resources

.PHONY: zanmei
zanmei:
	$(PYTHON) -m hymns.zanmei $(OPT)


.PHONY: hoc5
hoc5:
	$(PYTHON) -m hymns.hoc5 $(OPT)

.PHONY: mvccc
mvccc:
	$(PYTHON) -m hymns.mvccc $(OPT)

.PHONY: stats
stats:
	$(PYTHON) -m hymns.stats $(OPT)

.PHONY: extract-lyrics
extract-lyrics:
	$(PYTHON) -m hymns.extract $(OPT)

.PHONY: ibibles.net
ibibles.net:
	[ -e download/cut/books.txt ] || (cd download && curl -L -O http://download.ibibles.net/cut.zip && unzip -o cut.zip)

.PHONY: bible.cloud
bible.cloud:
	[ -e download/CMNUNV.epub ] || (cd download && curl -L -O https://bible.cloud/ebooks/epub/CMNUNV.epub)

download: zanmei hoc5 mvccc ibibles.net bible.cloud

#-------------------------------------------------------------------------------
MASTER := mvccc_master_keynote_blue.pptx

.PHONY: pptx
# create slides for sunday service
pptx:
	$(PYTHON) mvccc/slides.py $(OPT) --master_pptx=$(MASTER) --pptx=$(SUNDAY).pptx --flagfile=services/$(SUNDAY).flags
slides:pptx

.PHONY: pptx_to_text
# extract text from a pptx file
pptx_to_text:
ifdef PPTX
	$(PYTHON) mvccc/slides.py --extract_only --pptx $(PPTX)
else
	echo "make pptx_to_text PPTX=xxx.pptx"
endif

streamlit-slides:
	uv run streamlit run         \
	  --server.port=8501           \
	  mvccc/slidesapp.py           \
	  --server.baseUrlPath=slides  \
	  # END
	  # https://github.com/streamlit/streamlit/issues/521

ipykernel:
	uv run python -m ipykernel install --user --name zanmei --display-name "python(zanmei)"

notebook: ipykernel
	uv run jupyter notebook              \
	  --NotebookApp.open_browser=False       \
	  --NotebookApp.port=8088                \
	  --NotebookApp.base_url='/notebook/'    \
	  --NotebookApp.allow_remote_access=True \
	# END

jupyter:
	uv run jupyter notebook

#-------------------------------------------------------------------------------
VERSES := 約翰福音3:16
BIBLE_SOURCE ?= bible.cloud

.PHONY: scripture
scripture:
ifdef VERSES
	$(PYTHON) -m bible.scripture --bible_source=$(BIBLE_SOURCE) --bible_citations "$(VERSES)"
else
	$(PYTHON) -m bible.scripture --bible_source=$(BIBLE_SOURCE)
endif

.PHONY: scripture_esv
scripture_esv:
ifdef VERSES
	$(PYTHON) -m bible.scripture --bible_source=esv --bible_citations "$(VERSES)"
else
	$(PYTHON) -m bible.scripture --bible_source=esv
endif

.PHONY: scripture_compare
scripture_compare:
	$(PYTHON) -m bible.scripture --bible_source=ibibles.net --bible_text=download/cut/books.txt --bible_citations "$(VERSES)"
	$(PYTHON) -m bible.scripture --bible_source=bible.cloud --bible_text=download/CMNUNV.epub --bible_citations "$(VERSES)"

#-------------------------------------------------------------------------------
# development related

#-------------------------------------------------------------------------------
# code quality

.PHONY: format
format:
	$(PYTHON) -m ruff format .

.PHONY: lint
lint:
	$(PYTHON) -m ruff check .

.PHONY: fix
fix:
	$(PYTHON) -m ruff check --fix .

.PHONY: check
check: lint test

test: lint
	$(PYTHON) -m pytest --capture=no --verbose

# Run individual unittest file, e.g.
# 	make tests/bible/test_index.py
test_%.py: FORCE
	$(PYTHON) -m pytest -v --capture=no $@

.PHONY: ipython
ipython:
	uv run ipython

.PHONY: install-uv
install-uv:
	@command -v uv >/dev/null 2>&1 || pip install uv

.PHONY: uv-sync
uv-sync:
	uv sync --extra dev

.PHONY: uv-lock
uv-lock:
	uv lock

install-hooks:
	ln -sf ../../scripts/pre-commit .git/hooks/pre-commit

init: install-uv uv-sync download install-hooks

.PHONY: init-fast
init-fast: install-uv uv-sync install-hooks

#-------------------------------------------------------------------------------
# Docker yolo mode - sandbox for Claude Code

DOCKER_IMAGE := zanmei-yolo

.PHONY: docker-build
docker-build:
	docker build -t $(DOCKER_IMAGE) .

.PHONY: docker-yolo
docker-yolo:
	@docker image inspect $(DOCKER_IMAGE) &>/dev/null || $(MAKE) docker-build
	docker run -it --rm \
		-v "$(shell pwd):/opt/zanmei" \
		-v "$(HOME)/.claude:/home/yolo/.claude" \
		-v "$(HOME)/.config/claude-code:/home/yolo/.config/claude-code" \
		-v "$(HOME)/.config/opencode:/home/yolo/.config/opencode" \
		-w /opt/zanmei \
		$(DOCKER_IMAGE)
