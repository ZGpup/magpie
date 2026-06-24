# syntax=docker/dockerfile:1
#
# magpie — arm64-native image (Apple Silicon). NO amd64 emulation: the FROM is pinned to
# linux/arm64 so a build on an amd64 host fails fast rather than silently emulating.
#
# Contains: Rust (rustup stable), Python 3.12, uv, maturin, the jagua-rs `lbf` reference
# binary (built from a pinned commit), and the magpie package installed editable via maturin.
FROM --platform=linux/arm64 python:3.12-slim-bookworm

# ---- pinned versions (also recorded in README) ----
# jagua-rs has no 0.7.2 git tag; this commit is HEAD with Cargo.toml version 0.7.2.
ARG JAGUA_RS_REF=43e81373ef5ff403df708dea60162eed236dd251
ARG MATURIN_VERSION=1.14.1

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# ---- system build deps ----
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential curl git ca-certificates pkg-config \
    && rm -rf /var/lib/apt/lists/*

# ---- Rust toolchain (rustup, stable; edition 2024 needs rustc >= 1.85) ----
ENV RUSTUP_HOME=/usr/local/rustup \
    CARGO_HOME=/usr/local/cargo \
    PATH=/usr/local/cargo/bin:/opt/venv/bin:$PATH
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
        | sh -s -- -y --default-toolchain stable --profile minimal \
    && rustc --version && cargo --version

# ---- build the jagua-rs `lbf` reference optimizer (pinned commit) ----
# Phase-1 packing backend. Kept under /opt/jagua-rs so its bundled example instances
# (assets/) remain available for `lbf-demo` and as reference.
# Clone in its own layer (the cargo target cache mount below would otherwise pre-create
# /opt/jagua-rs and make `git clone` fail on a non-empty dir).
RUN git clone https://github.com/JeroenGar/jagua-rs.git /opt/jagua-rs \
    && git -C /opt/jagua-rs checkout ${JAGUA_RS_REF}
RUN --mount=type=cache,target=/usr/local/cargo/registry \
    --mount=type=cache,target=/opt/jagua-rs/target \
    cd /opt/jagua-rs \
    && cargo build --release -p lbf \
    && install -m 0755 target/release/lbf /usr/local/bin/lbf
ENV MAGPIE_LBF_BIN=/usr/local/bin/lbf \
    MAGPIE_LBF_ASSETS=/opt/jagua-rs/assets

# ---- Python env (uv) + maturin ----
RUN pip install --no-cache-dir uv
ENV VIRTUAL_ENV=/opt/venv
RUN uv venv ${VIRTUAL_ENV} --python 3.12 \
    && uv pip install "maturin==${MATURIN_VERSION}" pytest

# ---- build + install magpie (editable) ----
WORKDIR /app
# Copy only what the extension build needs first, for better layer caching.
COPY pyproject.toml Cargo.toml rust-toolchain.toml README.md ./
COPY src ./src
COPY python ./python
RUN --mount=type=cache,target=/usr/local/cargo/registry \
    --mount=type=cache,target=/app/target \
    maturin develop --release

# Bring in the rest (tests, scripts, data dir, docs).
COPY . .

# Default: pack the synthetic instance and report density + wall-clock.
CMD ["python", "-m", "magpie", "pack", "--synthetic"]
