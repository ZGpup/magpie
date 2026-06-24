IMAGE   ?= magpie:latest
DATA_DIR ?= $(CURDIR)/data
INSTANCE ?=

.PHONY: build run pack-file lbf-demo test core-version shell develop clean

## build the arm64 image (Rust + Python + lbf + magpie)
build:
	docker build -t $(IMAGE) .

## pack the synthetic instance inside the container; prints density + wall-clock
run:
	docker run --rm -v "$(DATA_DIR)":/app/data $(IMAGE) python -m magpie pack --synthetic

## pack a real instance file from ./data, e.g.: make pack-file INSTANCE=my_instance.json
pack-file:
	docker run --rm -v "$(DATA_DIR)":/app/data $(IMAGE) python -m magpie pack data/$(INSTANCE)

## Task 3: run lbf on a bundled jagua-rs example to confirm the toolchain + I/O
lbf-demo:
	docker run --rm $(IMAGE) bash /app/scripts/lbf_demo.sh

## run the pure-Python test suite inside the container
test:
	docker run --rm $(IMAGE) python -m pytest -q

## print the Rust extension version (proves maturin build + jagua-rs link)
core-version:
	docker run --rm $(IMAGE) python -c "import magpie; print(magpie.core_version())"

## drop into an interactive shell in the container
shell:
	docker run --rm -it -v "$(DATA_DIR)":/app/data $(IMAGE) bash

## local dev only (needs a local Rust toolchain + active venv): rebuild the extension
develop:
	maturin develop

clean:
	rm -rf target data/solutions
