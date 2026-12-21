# Build hooks and helpers of the eagle-vision build. Needs EV_PLAN and EV_ROOT; EV_HERE, when set, is the one checkout of the node.
# EV_TARGET: the branch nodes merge onto, in every repo
EV_TARGET=main
# EV_GATE_CHECKS: all runs the plan's Checks in each node's gate, node runs only the node's tests
EV_GATE_CHECKS=all
# EV_LINT_RE: matches a lint finding line, <path>:<line>[:<col>]: <message>
EV_LINT_RE='^[^ :]+:[0-9]+(:[0-9]+)?: '
# ev_repo <dir>: print the main checkout path of plan dir <dir> (. for a bare node id)
ev_repo() { ( cd "$EV_PLAN/$1" && git rev-parse --show-toplevel ); }
# ev_worktree_add <name> <dir>: create the node worktree at $EV_TARGET unless it exists
ev_worktree_add() { local r; r=$(ev_repo "$2") || return 1; [ -d "$r-ev/$1" ] || ( cd "$r" && git worktree add -q -b "ev/$1" "$r-ev/$1" "$EV_TARGET" ); }
# ev_worktree_paths <name> <dir>: print one "<label> <path>" line per checkout, the node's own first
ev_worktree_paths() { echo "$2 $(ev_repo "$2")-ev/$1"; }
# ev_worktree_remove <name> <dir>: remove the node worktree and its branch
ev_worktree_remove() { local r; r=$(ev_repo "$2") || return 1; ( cd "$r" && git worktree remove "$r-ev/$1" && git branch -d "ev/$1" ); }
# ev_deps <name> <dir>: install the node checkout's dependencies; non-zero fails
ev_deps() { :; }
# ev_upstream_sync <dir>: bring the repo of plan dir <dir> up to date with its upstream before nodes branch
ev_upstream_sync() { :; }
# ev_setup <name> <dir>: prepare the probe checkout after the dependencies, before the build; non-zero fails
ev_setup() { :; }
# ev_teardown <name> <dir>: undo ev_setup when the probe checkout is removed
ev_teardown() { :; }
# ev_lead <id> <dir>: run lead node <id>'s steps in the lead's checkout of plan dir <dir>
ev_lead() { :; }
# ev_build <name> <dir>: build the node checkout; non-zero fails
ev_build() { :; }
# ev_format <name> <dir> <file>...: fix and format only the given files, paths from the node checkout root; non-zero fails
ev_format() { :; }
# ev_smoke <name> <dir>: smoke-test the built probe checkout, e.g. collect its tests; non-zero fails
ev_smoke() { :; }
# ev_lint <name> <dir>: print one finding line per lint finding in the node checkout, exit non-zero if there is any. The gate marks new files intent-to-add (git add -N .) first
ev_lint() { :; }
# ev_wave_build <dir>=<sha> ...: build the merged target after the merge, <sha> being its tip before the merge; non-zero is red
ev_wave_build() { :; }
# ev_subject <id>: print the commit subject of node <id>
ev_subject() { local t=feat; case "${1##*/}" in fix-*) t=fix ;; esac; case "$1" in */*) echo "$t(${1%%/*}): ${1##*/}" ;; *) echo "$t: $1" ;; esac; }
[ -f "$EV_PLAN/build.sh" ] && . "$EV_PLAN/build.sh"
# EV_HERE: every node name maps to the one checkout
[ -z "$EV_HERE" ] || ev_worktree_paths() { echo "$2 $EV_HERE"; }
ev_pkg() { ev_worktree_paths "$1" "$2" | { read -r _ p; echo "$p"; }; }
ev_node_subject() { uv run --script "$(dirname "${BASH_SOURCE[0]}")/focus.py" subject "$EV_PLAN" "$1" 2> /dev/null || ev_subject "$1"; }
ev_fp() { local l p; while read -r l p; do echo "$l $(cd "$p" && git rev-parse "$EV_TARGET")"; done < <(ev_worktree_paths "$1" "$2") | git hash-object --stdin; }
ev_sync() { local l p; while read -r l p; do ( cd "$p" || { echo "SYNC_FAIL $l missing $p"; exit 0; }; git merge-base --is-ancestor "$EV_TARGET" HEAD && exit 0; if git merge-base --is-ancestor HEAD "$EV_TARGET"; then git merge -q --ff-only "$EV_TARGET" > /dev/null 2>&1 || echo "SYNC_FAIL $l local changes overlap $EV_TARGET"; else echo "SYNC_SKIP $l has node commits"; fi ) < /dev/null; done < <(ev_worktree_paths "$1" "$2"); }
ev_rows() { local l p b; while read -r l p; do ( cd "$p" 2> /dev/null && b=$(git branch --show-current) && echo "ROW $1 $l $p ${b:--} $(git rev-parse HEAD) $(git rev-parse "$EV_TARGET") $(git rev-list --count "$EV_TARGET"..HEAD) $(git status --porcelain | wc -l | tr -d " ")" || echo "ROW_MISSING $1 $l" ); done < <(ev_worktree_paths "$1" "$2"); }
ev_keep() { local l p; while read -r l p; do cd "$p" 2> /dev/null || { echo "nocd $l"; return; }; [ -z "$(git status --porcelain)" ] || { echo "dirty $l"; return; }; git merge-base --is-ancestor HEAD "$EV_TARGET" || { echo "notontarget $l"; return; }; done < <(ev_worktree_paths "$1" "$2"); }
