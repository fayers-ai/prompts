set quiet
ts_test_heap_mb := "4096"
export LLM_PROMPTS_DEV_RUN := "1"
export PYTEST_QUIET_PROGRESS := "1"
# No recipe or test may wait on an editor, such as a git rebase or commit that wants a message.
export EDITOR := "true"
export VISUAL := "true"
export GIT_EDITOR := "true"
export GIT_SEQUENCE_EDITOR := "true"
ts_test_timeout_seconds := "900"
ts_test_case_timeout_ms := "60000"
slot := "python3 tests/slot/run_slot.py"
quiet := "python3 " + justfile_directory() + "/tests/support/run/quiet_run.py"
low := `command -v nice > /dev/null && echo "nice -n 10"`
# Half the host's cores, at least 4.
test_cores := `n="$(getconf _NPROCESSORS_ONLN)"; echo $(( n / 2 > 4 ? n / 2 : 4 ))`

@_default:
    {{slot}} {{just_executable()}} _affected

# Run everything, as CI does.
@all:
    {{slot}} {{just_executable()}} _full

_full: lint _local

# Lint, the static checks and only the tests the change can affect.
_affected: lint _affected-checks

[parallel]
_affected-checks: _static-affected test-affected test-ts-affected

[parallel]
ci: ci-checks test-cov (test-ts '2')

[parallel]
ci-checks: lint-check _static

[parallel]
_local: _checks test

[parallel]
_checks: _static (test-ts '2')

[parallel]
_static: type-check type-check-ts test-scripts _static-core duplicates ts-duplicates ts-lint

[parallel]
_static-affected: test-scripts _static-core ts-lint _static-py-affected _static-ts-affected

_static-core: check name-check validate-mods dead-code ascii-code file-length folder-limit

# Run mypy and pylint duplicate-code only when a Python file changed.
_static-py-affected:
    #!/usr/bin/env bash
    set -eu
    [ "$(python3 tests/affect/affected.py has py)" = yes ] || exit 0
    {{just_executable()}} type-check duplicates

# Run tsc and jscpd only when a TS or JS file changed.
_static-ts-affected:
    #!/usr/bin/env bash
    set -eu
    [ "$(python3 tests/affect/affected.py has ts)" = yes ] || exit 0
    {{just_executable()}} type-check-ts ts-duplicates

@_uv:
    uv -V > /dev/null 2>&1 || { echo 'Please install uv: https://docs.astral.sh/uv/getting-started/installation/'; exit 1;}

lint: _uv
    uv run ruff check --quiet --fix src/ tests/
    uv run ruff format --quiet src/ tests/

lint-check: _uv
    uv run ruff check src/ tests/

# Report unused imports and arguments and unreachable code. Vulture rates other dead code below min_confidence.
dead-code: _uv
    uv run vulture

duplicates: _uv
    {{low}} {{quiet}} uv run pylint --score=n --disable=all --enable=duplicate-code src/

# Report TypeScript duplicates in the pi extensions, with the same minimum lines as pylint.
ts-duplicates: _pnpm
    {{low}} {{quiet}} pnpm --config.verify-deps-before-run=false exec jscpd --min-lines 6 --threshold 0 --silent --ignore '**/node_modules/**' src/llm_prompts/prompts/pi/extensions

# Fail on a new source file since the merge base with origin/main that is over cline-hooks' MAX_FILE_LINES, or a changed one that grew past 10% over it.
file-length: _uv
    {{quiet}} uv run python -m cline_hooks.quality.file_length

# Fail where a file this branch adds takes a folder to the file limit, as the push check does.
folder-limit: _uv
    {{quiet}} uv run python -m llm_prompts.guards.folders.check

# Lint the pi extensions. _pnpm installs first, so pnpm exec does not reinstall while other checks run.
ts-lint: _pnpm
    log="${TMPDIR:-/tmp}/biome-lint-$$.log"; RAYON_NUM_THREADS=4 RUST_BACKTRACE=1 {{low}} {{quiet}} pnpm --config.verify-deps-before-run=false exec biome lint --diagnostic-level=warn --error-on-warnings --log-level=error --log-file="$log" || { s=$?; echo "biome lint exited $s. Its log is $log" >&2; exit $s; }

# Fail on any non-ascii character in code. Write one as an escape such as \u00b7.
ascii-code:
    git --no-pager grep -nP '[^\x00-\x7f]' -- '*.py' '*.ts' '*.js' '*.mjs'; test $? -eq 1

type-check: _uv
    {{slot}} {{low}} uv run mypy src/ tests/

@_pnpm:
    [ ! -L node_modules ] || { echo 'node_modules is a symlink, so pnpm would write into the checkout it points at. Remove it and run pnpm install in this checkout.' >&2; exit 1; }
    pnpm install --frozen-lockfile --reporter=silent

type-check-ts: _pnpm
    {{slot}} {{low}} pnpm type-check

test: _uv
    TEST_CORES={{test_cores}} {{slot}} {{low}} uv run pytest -q --no-header --disable-warnings --nf -n auto --dist worksteal

# Run the Python tests marked platform_specific.
test-macos: _uv
    TEST_CORES={{test_cores}} {{slot}} {{low}} uv run pytest -q --no-header --disable-warnings --nf -n auto --dist worksteal --durations=25 -m platform_specific

# Run with coverage, or only one shard of the tests, such as '2/3'.
test-cov shard='': _uv
    TEST_SHARD={{shard}} TEST_CORES={{test_cores}} {{slot}} {{low}} uv run pytest -q --no-header --disable-warnings --nf -n auto --dist worksteal --cov=. --cov-report=xml

# Run one shard with coverage and write a fresh testmon database for later affected runs.
test-baseline shard='': _uv
    TEST_SHARD={{shard}} TEST_CORES={{test_cores}} {{slot}} {{low}} uv run pytest -q --no-header --disable-warnings -n auto --dist worksteal --cov=. --cov-report=xml --testmon --testmon-noselect

# Run one shard's tests that testmon and tests/affect/affected.py select, or the whole shard with coverage when a shared file changed.
test-cov-affected shard='': _uv
    #!/usr/bin/env bash
    set -eu
    mapped="$(uv run python tests/affect/affected.py python)"
    if [ "$mapped" = ALL ]; then {{just_executable()}} test-cov {{shard}}; exit; fi
    TEST_SHARD={{shard}} TEST_CORES={{test_cores}} {{slot}} {{low}} uv run pytest -q --no-header --disable-warnings --testmon -n auto --dist worksteal
    [ -n "$mapped" ] || exit 0
    TEST_SHARD={{shard}} TEST_CORES={{test_cores}} {{slot}} {{low}} uv run pytest -q --no-header --disable-warnings -p no:testmon -n auto --dist worksteal $mapped

# Run the Python tests testmon and tests/affect/affected.py select, or all of them when a shared file changed.
test-affected: _uv
    #!/usr/bin/env bash
    set -eu
    mapped="$(uv run python tests/affect/affected.py python)"
    if [ "$mapped" = ALL ]; then {{just_executable()}} test; exit; fi
    TEST_CORES={{test_cores}} {{slot}} {{low}} uv run pytest -q --no-header --disable-warnings --testmon -n auto --dist worksteal
    [ -n "$mapped" ] || exit 0
    TEST_CORES={{test_cores}} {{slot}} {{low}} uv run pytest -q --no-header --disable-warnings -p no:testmon -n auto --dist worksteal $mapped

# Run the TS tests that vitest finds affected by a change since the branch upstream or origin's default branch.
test-ts-affected: _pnpm _uv
    #!/usr/bin/env bash
    set -eu
    chosen="$(python3 tests/affect/affected.py ts)"
    min=1
    select=(--changed "$(python3 tests/affect/affected.py base)" --passWithNoTests)
    if [ "$chosen" = ALL ]; then min=2; select=(); fi
    TS_TEST_CASE_TIMEOUT_MS={{ts_test_case_timeout_ms}} MIN_ACTIVE_RUNS=$min NODE_OPTIONS=--max-old-space-size={{ts_test_heap_mb}} TEST_CORES={{test_cores}} {{slot}} {{low}} uv run python tests/worker_share.py node tests/ts/temp-root.mjs node tests/ts/run-with-timeout.mjs {{ts_test_timeout_seconds}} node_modules/.bin/vitest run --maxWorkers={share} "${select[@]}"

test-ts min_runs='1' *filters='': _pnpm _uv
    TS_TEST_CASE_TIMEOUT_MS={{ts_test_case_timeout_ms}} MIN_ACTIVE_RUNS={{min_runs}} NODE_OPTIONS=--max-old-space-size={{ts_test_heap_mb}} TEST_CORES={{test_cores}} {{slot}} {{low}} uv run python tests/worker_share.py node tests/ts/temp-root.mjs node tests/ts/run-with-timeout.mjs {{ts_test_timeout_seconds}} node_modules/.bin/vitest run --maxWorkers={share} ${TEST_SHARD:+--shard=$TEST_SHARD} {{filters}}

test-scripts:
    {{low}} node tests/ts/temp-root.mjs node --test --test-reporter=./tests/ts/run/quiet-reporter.mjs .github/scripts/*.test.js .github/scripts/*/*.test.js .github/scripts/*/*/*.test.js

check: _uv
    {{low}} {{quiet}} uv run fai-prompts dev check

# Run the CI name check from fayers-ai/ci. It skips with one line where the fetch fails.
name-check: _uv
    uv run python tests/support/run/ci/name_check.py

# Validate the Claude Code mod plugins with claude, each with the shared core copied in as the installer does. It skips where claude is not on PATH.
validate-mods:
    #!/usr/bin/env bash
    command -v claude > /dev/null || { echo 'validate-mods: claude is not on PATH, skipping.'; exit 0; }
    scratch="$(mktemp -d)"
    trap 'rm -r "$scratch"' EXIT
    for plugin in src/llm_prompts/prompts/claude-code/mods/*/; do
        cp -r "${plugin%/}" "$scratch/"
        cp -r src/llm_prompts/prompts/pi/extensions/core "$scratch/$(basename "$plugin")/core"
        {{quiet}} claude plugin validate --strict "$scratch/$(basename "$plugin")" || exit 1
    done

# Install llm-prompts for pi into a temporary home, launch pi against a stub model, and check the rules, skills and extensions load. It needs the network for npm and spends no model tokens.
uat-pi: _pnpm _uv
    {{quiet}} uv run python -m tests.uat.pi_core

# Install llm-prompts for Claude Code into a temporary home, launch Claude Code against a stub model, and check the rules and skills load. It needs the network for npm and spends no model tokens.
uat-claude: _pnpm _uv
    {{quiet}} uv run python -m tests.uat.claude_core

# Install llm-prompts for Codex into a temporary home, launch Codex against a stub model, and check the rules and skills load. It spends no model tokens.
uat-codex: _pnpm _uv
    {{quiet}} uv run python -m tests.uat.codex_core

# Install llm-prompts for OpenCode into a temporary home, launch OpenCode against a stub model, and check the rules and skills load. It needs the network for npm and spends no model tokens.
uat-opencode: _pnpm _uv
    {{quiet}} uv run python tests/uat/opencode_core.py

# Install llm-prompts for Antigravity into a temporary home, launch the real agy CLI against a stub Gemini server, and check the rules and skills reach the request. It downloads the CLI and spends no model tokens.
uat-antigravity: _uv
    {{quiet}} uv run python tests/uat/antigravity_core.py

# Seed state for the upgrade smoke test. Setup of the latest release already seeds all of it.
upgrade-seed:
    @echo 'upgrade-seed: the latest release setup holds all the state upgrade-smoke checks.'

# Check an upgraded install: the tool env's startup imports, an update under the hook resource caps, and Claude Code files that match this checkout.
upgrade-smoke: _uv
    #!/usr/bin/env bash
    fail() { echo "upgrade-smoke: $*" >&2; exit 1; }
    tool_python="$(uv tool dir)/llm-prompts/bin/python"
    [ -x "$tool_python" ] || fail "no llm-prompts tool env at $tool_python."
    startup_check="$(uv run python -c 'from llm_prompts.tools.env.last_good import STARTUP_CHECK; print(STARTUP_CHECK)')" \
        || fail "this checkout cannot report its startup check."
    "$tool_python" -c "$startup_check" || fail "the installed tool env cannot run '$startup_check'."
    # Runs a command under the data, CPU and git pack caps the installed cline-hooks gives its hooks and their children.
    hook_capped() {
        "$tool_python" -c '
    import os, resource, sys
    from cline_hooks._main import _limit_resources
    _limit_resources()
    data = resource.getrlimit(resource.RLIMIT_DATA)[0]
    cap = "no data limit" if data == resource.RLIM_INFINITY else f"a {data >> 20} MB data limit"
    print(f"upgrade-smoke: running {sys.argv[1:]} under {cap}.", file=sys.stderr)
    os.execvp(sys.argv[1], sys.argv[1:])
    ' "$@"
    }
    hook_capped gh --version > /dev/null || fail "gh failed under the cline-hooks resource caps (CLINE_HOOKS_MAX_MEMORY_MB)."
    hook_capped fai-prompts update < /dev/null \
        || fail "fai-prompts update failed under the cline-hooks resource caps (CLINE_HOOKS_MAX_MEMORY_MB)."
    rendered="$(cd "$(mktemp -d)" && pwd -P)"
    trap 'rm -r "$rendered"' EXIT
    # The render reads the MCP servers, and so the memory tool names agents list, from .claude.json.
    if [ -f "$HOME/.claude.json" ]; then cp "$HOME/.claude.json" "$rendered/"; fi
    # Renders with this checkout's code and the overlay packages the upgrade installed.
    PYTHONPATH='{{justfile_directory()}}/src' "$tool_python" -c 'from llm_prompts.cli import main; raise SystemExit(main())' \
        install claude-code --no-update --root "$rendered" > /dev/null \
        || fail "this checkout cannot render the claude-code files."
    # Skills embed their own install path.
    find "$rendered/.claude" -type f -exec env FROM="$rendered" perl -pi -e 's/\Q$ENV{FROM}\E/$ENV{HOME}/g' {} +
    for dir in rules agents; do
        diff -r "$rendered/.claude/$dir" "$HOME/.claude/$dir" \
            || fail "~/.claude/$dir does not match what this checkout builds."
    done
    for skill in "$rendered"/.claude/skills/*; do
        diff -r "$skill" "$HOME/.claude/skills/${skill##*/}" \
            || fail "~/.claude/skills/${skill##*/} does not match what this checkout builds."
    done
    echo 'upgrade-smoke: the upgraded install matches this checkout.'
