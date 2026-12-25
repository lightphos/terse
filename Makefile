.PHONY: terse vscode-terse install-vscode-terse compile tcc tcc1 bootstrap test clean help tst verify verify-all

# On macOS, `gcc` is usually Apple clang. Override: make CC=gcc-14
export CC ?= clang

# Host Python compiler and sources (adjust if your layout differs)
PYTHON   ?= python3
TERSEC   ?= compiler/tersec.py
TERSEC_TEST ?= compiler/test_compiler.py
TC_SRC   ?= compiler/tc.te
OUT      ?= $(HOME)/.terse/out

STAGE0   := $(OUT)/tc-stage0
STAGE1   := $(OUT)/tc-stage1
TC       := $(OUT)/tc

# App sources
dir ?= src
tdir ?= tst

define RUN_OUT
	@if [ -f "$(1).exe" ]; then "$(1).exe"; \
	 elif [ -f "$(1)" ]; then "$(1)"; \
	 else echo "missing $(1) (.exe)"; exit 1; fi
endef

help:
	@echo "Targets:"
	@echo "  make run.NAME    - compile and run src/NAME.te with host tersec and run"
	@echo "  make run.db      - run the SQLite database example (requires --feature sqlite)"
	@echo "  make tst.NAME    - tst/t_NAME.te"
	@echo "  make tst         - run all tst t_*.te file"
	@echo "  make verify      - run host unit tests and all top-level Terse tests"
	@echo "  make verify-all  - explicit alias for the combined verification gate"
	@echo "  make clean"
	@echo "CC=$(CC)  (export CC=... to change C compiler used by tc stages)"

all: verify

# Combined host gate: Python unit tests + all top-level Terse tst/t_*.te programs.
verify: verify-all

verify-all:
	$(PYTHON) $(TERSEC_TEST)
	$(PYTHON) support/run_tst.py

# --- Bootstrap ----------------------------------------------------------
# Host-generated C for tc.te is ~130KB and fine.
# Native stage0 emit is much larger (nested statement-exprs) and often OOMs
# the C compiler on Windows (cc1.exe) when compiling full tc.te.
# Default tcc1 uses the host again (reliable). Optional: make tcc1-native
tcc:
	@mkdir -p $(OUT)
	$(PYTHON) $(TERSEC) build $(TC_SRC) -o $(STAGE0) -f --no-libs

# Reliable stage1: same as stage0 source, rebuilt by host under a new name
tcc1: tcc
	@mkdir -p $(OUT)
	$(PYTHON) $(TERSEC) build $(TC_SRC) -o $(STAGE1) --no-libs
	@echo "tcc1: host-built $(STAGE1) (use make tcc1-native to try stage0 self-compile)"

# Experimental: stage0 compiles tc.te (may OOM on Windows/low-RAM)
tcc1-native: tcc
	@mkdir -p $(OUT)
	CC=$(CC) $(STAGE0) $(TC_SRC) $(STAGE1)

# Full native chain when tcc1-native works on your machine
bootstrap: tcc1
	@mkdir -p $(OUT)
	@if [ -x "$(STAGE1)" ]; then \
	  CC=$(CC) $(STAGE1) $(TC_SRC) $(TC) || \
	  ($(PYTHON) $(TERSEC) build $(TC_SRC) -o $(TC) --no-libs && echo "bootstrap: host fallback -> $(TC)"); \
	else \
	  $(PYTHON) $(TERSEC) build $(TC_SRC) -o $(TC) --no-libs; \
	fi

# Smoke: host builds stage0; stage0 compiles a tiny program (not full tc.te)
bootstrap-verify: tcc
	@mkdir -p $(OUT)
	@echo "==> host stage0"
	@test -x "$(STAGE0)" || test -f "$(STAGE0)" || (echo "missing $(STAGE0)" && exit 1)
	@printf '%s\n' 'go { pr(42) }' > $(OUT)/_bv_hi.te
	@echo "==> stage0 compile"
	@CC=$(CC) $(STAGE0) $(OUT)/_bv_hi.te $(OUT)/_bv_hi && \
	  test -f $(OUT)/_bv_hi -o -f $(OUT)/_bv_hi.exe || \
	  (echo "bootstrap-verify: stage0 failed (use host if OOM on full tc.te)" && exit 1)
	@echo "==> stage0 typed lists"
	@CC=$(CC) $(STAGE0) tst/t_native_typed_lists.te $(OUT)/_bv_native_lists
	@$(PYTHON) -c 'import os,subprocess,sys; p=sys.argv[1]; p=p+".exe" if os.name=="nt" and not os.path.exists(p) else p; r=subprocess.run([p],capture_output=True,text=True); assert r.returncode==0, r.stderr; assert r.stdout=="3\n31\n1\nnative\n", repr(r.stdout)' $(OUT)/_bv_native_lists
	@echo "bootstrap-verify: OK"

# --- Compile & run apps -------------------------------------------------

# Native compiler: ./out/tc <source.te> <output>
# (CLI is positional; not -o)
te.%:
	@mkdir -p $(OUT)
	CC=$(CC) $(TC) $(dir)/$*.te $(OUT)/$*
	$(OUT)/$*

# Host Python compiler
bld.%:
	@mkdir -p $(OUT)
	$(PYTHON) $(TERSEC) build $(dir)/$*.te -o $(OUT)/$* -f

run.%: bld.%
	$(call RUN_OUT,$(OUT)/$*)

run.db:
	@mkdir -p $(OUT)
	$(PYTHON) $(TERSEC) run $(dir)/db.te -o $(OUT)/db --feature sqlite

tst.%:
	@@mkdir -p $(OUT)
	@$(PYTHON) $(TERSEC) build $(tdir)/$*.te -f -o $(OUT)/$*
	$(call RUN_OUT,$(OUT)/$*)

# --- VS Code extension / tests ------------------------------------------

vscode-terse:
	npm install -g @vscode/vsce || true
	cd vscode-terse && npm install && npm run compile && npm run package

install-vscode-terse:
	cd vscode-terse && code --install-extension vscode-terse-0.0.1.vsix

tst:
	mkdir tmp || true
	@echo "Running all tst/t_*.te tests"
	@rm -rf $(OUT)
	@for f in tst/t_*.te; do \
	    printf '.'; \
		base=$$(basename $$f .te); \
		$(MAKE) --no-print-directory tst.$$base; \
	done
	@echo ""

clean:
	rm -rf $(OUT)

wzone:
	find . -name "*Zone*" -exec rm {} \;

zit:
	cd .. && zip -r terse.zip terse -x "terse/.venv/*" -x "terse/.git*/*" -x "terse/.claude/*"

uzit:
	cd .. && unzip -o terse-refactored.zip

srv:
	@curl -s http://localhost:8765/
	@curl -s http://localhost:8765/api
	@curl -s http://localhost:8765/echo -d '{"msg":"hello"}' -H "Content-Type: application/json"
