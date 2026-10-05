# syntax=docker/dockerfile:1.4
# rtlscout layer on top of the rtlscout_base image (built from .devcontainer/base; rtlscout-owned, not
# the shared oss_eda_dev_base — build_image.sh builds rtlscout_base from scratch if absent).
#
# NOTE: Flowy / Mockturtle / ABC are intentionally NOT part of the public release.
# This layer therefore only adds the ELAU reference designs on top of the OSS EDA base
# (OpenROAD, Yosys, Verilator, OpenSTA, sv2v, svase, bender, morty, trace2power).

FROM rtlscout_base:latest

USER root

# ELAU reference designs (used by some agent prompts)
RUN git clone --depth 1 https://github.com/pulp-platform/ELAU /app/ELAU

# nano: the base image ships no editor, so git falls back to `editor` and fails on commit messages
RUN apt-get update && apt-get install -y --no-install-recommends nano \
    && rm -rf /var/lib/apt/lists/*

# Lean 4 (elan + the toolchain spire's design-db Lean tier pins) — DISABLED for now: Lean currently rides in
# as a read-only mount of the host's ELAN_HOME (see entrypoint_agent.sh). Adds ~3 GB to the image.
# LEAN_TOOLCHAIN must match LEAN_TOOLCHAIN in deps/spire-hdl/src/spire/design_db/lean/bridge.py, else elan
# downloads the other version on the first `lake build` (fails under network=none).
# ARG LEAN_TOOLCHAIN=leanprover/lean4:v4.33.1
# ENV ELAN_HOME=/opt/elan
# ENV PATH=/opt/elan/bin:$PATH
# RUN curl -sSfL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh \
#       | sh -s -- -y --no-modify-path --default-toolchain "$LEAN_TOOLCHAIN" \
#     && chmod -R a+rX "$ELAN_HOME" \
#     && lake --version

USER vscode
WORKDIR /app
