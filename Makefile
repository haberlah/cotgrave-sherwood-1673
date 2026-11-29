PYTHON ?= python3
VERSION ?= v1.0.0
PORT ?= 8673

.PHONY: help build build-fast release verify serve vision-bin clean

help:
	@echo "Targets:"
	@echo "  make build       Rebuild SQLite, JSON, CSVs, text, Python CLI, 6-sheet Excel, and offline HTML app"
	@echo "  make build-fast  Rebuild everything except the 6-sheet Excel workbook (~15 s)"
	@echo "  make release     Package all versioned GitHub Release assets + SHA256SUMS.txt into release/"
	@echo "  make verify      Run corpus integrity tests, JS syntax checks, and CLI smoke tests"
	@echo "  make serve       Serve dist/ locally on http://127.0.0.1:$(PORT)/"
	@echo "  make vision-bin  Compile macOS Apple Vision line-anchor helper (bin/vision_lines)"
	@echo "  make clean       Remove generated dist/ (except cached WebP scans), release/, and share/"

build:
	PYTHONPATH=src $(PYTHON) src/build_corpus_data.py
	PYTHONPATH=src $(PYTHON) src/build_excel_workbook.py
	PYTHONPATH=src $(PYTHON) src/build_portable_app.py

build-fast:
	PYTHONPATH=src $(PYTHON) src/build_corpus_data.py
	PYTHONPATH=src $(PYTHON) src/build_portable_app.py

release: build
	PYTHONPATH=src $(PYTHON) src/build_release_assets.py --version $(VERSION)

verify:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v

serve:
	cd dist && $(PYTHON) -m http.server $(PORT) --bind 127.0.0.1

vision-bin:
	mkdir -p bin
	swiftc -O -framework Vision -framework AppKit -framework CoreGraphics src/vision_lines.swift -o bin/vision_lines

clean:
	rm -rf release share
	find dist -mindepth 1 -maxdepth 1 ! -name images -exec rm -rf {} + 2>/dev/null || true
