#!/bin/bash
# entrypoint_agent.sh — environment bootstrap for orchestrated (docker run) containers.
#
# Invoked FROM THE MOUNTED REPO (no image rebuild needed) by ContainerSandbox when a bootstrap is
# requested. Runs as the host uid like every other sandbox command — no root phase: the repo-pinned
# spire is used straight off the read-only repo mount via PYTHONPATH (src layout), with a `spire`
# CLI wrapper on PATH, so nothing is installed and the whole thing works with network=none.
# Env contract (set by the sandbox spec):
#   RTLSCOUT_REPO        — mounted repo root; spire comes from $RTLSCOUT_REPO/deps/spire-hdl/src
#   ELAN_HOME (optional) — mounted Lean toolchain root; $ELAN_HOME/bin is prepended to PATH
#   OPENCODE_HOME (optional) — mounted folder with a pinned bin/opencode, put on PATH before the image's
# All other env vars (HOME, SPIREHDL_DB_PATH, provider keys, ...) pass through unchanged.
set -eu

export PYTHONPATH="$RTLSCOUT_REPO/deps/spire-hdl/src${PYTHONPATH:+:$PYTHONPATH}"

BIN=$(mktemp -d /tmp/agentbin.XXXXXX)
cat > "$BIN/spire" <<'EOF'
#!/bin/bash
# exact console-script semantics: `spire db verify ...` etc. (python -m spire.design_db would
# prepend its own "db", double-dispatching agent commands). The repo itself is on the path of this
# command only: the gate of a slot with an `rtlscout_metric` measures designs with RTLScout's costs.
PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}$RTLSCOUT_REPO" \
    exec python3 -c 'import sys; from spire.design_db.cli import main; sys.exit(main(sys.argv[1:]))' "$@"
EOF
chmod 755 "$BIN/spire"

# pyenv_eda carries every third-party dependency spire needs (aigverse, numpy, ...).
export PATH="$BIN:/home/vscode/pyenv_eda/bin:${ELAN_HOME:+$ELAN_HOME/bin:}/usr/local/bin:$PATH"
export PATH="${OPENCODE_HOME:+$OPENCODE_HOME/bin:}$PATH"   # a pinned opencode before the image's

# The image bakes XDG dirs under /home/vscode (unwritable at the host uid); point them at the
# writable HOME so opencode can refresh its model catalog instead of failing back to the stale
# baked one (which predates current model ids).
export XDG_CACHE_HOME="$HOME/.cache" XDG_DATA_HOME="$HOME/.local/share" \
       XDG_CONFIG_HOME="$HOME/.config" XDG_STATE_HOME="$HOME/.local/state"
mkdir -p "$XDG_CACHE_HOME" "$XDG_DATA_HOME" "$XDG_CONFIG_HOME" "$XDG_STATE_HOME"
exec "$@"
