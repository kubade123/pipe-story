#!/usr/bin/env bash
# PipeStory self-test on Linux (docs/SELFTEST.md).
#
#   tools/selftest.sh            pytest + every simulated scenario x voice through the
#                                pipeline with the fake LLM (free, no network)
#   tools/selftest.sh --live     ... then the live story evaluation with Claude Haiku 5.5
#                                (tracks en:roast,en:coach,en:noir,id:roast,id:mbak-senja;
#                                cost guard: --max-calls 400, --max-usd 0.25)
#
# Anything after --live is passed to tools/story-eval (e.g. --max-usd 0.10 --scenarios quiet-day).
# The API key is read by story-eval itself from ANTHROPIC_API_KEY or
# ~/.config/pipestory/anthropic.env; this script never reads or prints it.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
LIVE=0
EVAL_ARGS=()
for a in "$@"; do
  if [[ "$a" == "--live" ]]; then LIVE=1; else EVAL_ARGS+=("$a"); fi
done
if [[ ${#EVAL_ARGS[@]} -gt 0 && $LIVE -eq 0 ]]; then
  echo "usage: tools/selftest.sh [--live [story-eval options]]" >&2
  exit 2
fi

PY="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PY" ]]; then
  echo "== setting up $ROOT/.venv"
  if command -v uv >/dev/null; then
    uv venv -q "$ROOT/.venv" && uv pip install -q --python "$ROOT/.venv/bin/python" -e "./pipeline[dev,anthropic]" || exit 2
  else
    python3 -m venv "$ROOT/.venv" && "$ROOT/.venv/bin/python" -m pip install -q -e "./pipeline[dev,anthropic]" || exit 2
  fi
fi

FAIL=0
SUMMARY=()
LOGDIR="$ROOT/selftest-report/logs"
mkdir -p "$LOGDIR"
STAMP="$(date +%Y%m%d-%H%M%S)"

echo "== 1/3 pytest (pipeline)"
if (cd pipeline && "$PY" -m pytest -q) >"$LOGDIR/$STAMP-pytest.log" 2>&1; then
  SUMMARY+=("pytest:        $(tail -1 "$LOGDIR/$STAMP-pytest.log")")
else
  FAIL=1
  tail -30 "$LOGDIR/$STAMP-pytest.log"
  SUMMARY+=("pytest:        FAILED: $(tail -1 "$LOGDIR/$STAMP-pytest.log") (log: $LOGDIR/$STAMP-pytest.log)")
fi

echo "== 2/3 all scenarios x voices through the pipeline (fake LLM)"
if "$PY" tools/story-eval --provider fake --label fake --max-calls 100000 >"$LOGDIR/$STAMP-fake.log" 2>&1; then
  SUMMARY+=("scenarios/fake: $(grep '^story-eval:' "$LOGDIR/$STAMP-fake.log"); $(grep 'privacy:' "$LOGDIR/$STAMP-fake.log" | sed 's/^ *//')")
else
  FAIL=1
  tail -30 "$LOGDIR/$STAMP-fake.log"
  SUMMARY+=("scenarios/fake: FAILED (log: $LOGDIR/$STAMP-fake.log)")
fi
FAKE_REPORT="$(grep '^report:' "$LOGDIR/$STAMP-fake.log" | cut -d' ' -f2-)"

LIVE_REPORT=""
if [[ $LIVE -eq 1 ]]; then
  echo "== 3/3 live story evaluation (Claude, cost guard on)"
  CMP=()
  BASE="$(ls -1d "$ROOT"/selftest-report/*-baseline 2>/dev/null | sort | tail -1)"
  if [[ -n "$BASE" && -f "$BASE/summary.json" ]]; then CMP=(--compare "$BASE/summary.json"); fi
  "$PY" tools/story-eval --label live "${CMP[@]}" "${EVAL_ARGS[@]}" 2>&1 | tee "$LOGDIR/$STAMP-live.log"
  rc=${PIPESTATUS[0]}
  [[ $rc -ne 0 ]] && FAIL=1
  LIVE_REPORT="$(grep '^report:' "$LOGDIR/$STAMP-live.log" | cut -d' ' -f2-)"
  SUMMARY+=("live:          $(grep '^story-eval:' "$LOGDIR/$STAMP-live.log" || echo "did not finish (exit $rc)")")
  # no silent PASS: missing package/key or 0 live calls is a failure with its reason
  while IFS= read -r l; do SUMMARY+=("               $l"); done < <(grep -hE '^LIVE EVALUATION (NOT POSSIBLE|FAILED)' "$LOGDIR/$STAMP-live.log")
  while IFS= read -r l; do SUMMARY+=("               $l"); done < <(grep -E '^  (roast |coach |noir |en:|id:|language |judge |cost |privacy: |title |before |mode [a-z]+ +pass|mode portfolio precision)' "$LOGDIR/$STAMP-live.log" | sed 's/^ *//')
else
  echo "== 3/3 live story evaluation skipped (use --live)"
fi

echo
echo "================ PipeStory self-test ================"
printf '%s\n' "${SUMMARY[@]}"
[[ -n "$FAKE_REPORT" ]] && echo "fake report:   $FAKE_REPORT"
[[ -n "$LIVE_REPORT" ]] && echo "live report:   $LIVE_REPORT"
if [[ $FAIL -eq 0 ]]; then echo "RESULT: PASS"; else echo "RESULT: FAIL"; fi
exit $FAIL
