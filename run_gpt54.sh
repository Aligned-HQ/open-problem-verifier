#!/bin/bash
set -euo pipefail

# Run prompt.tex from a subdirectory through GPT-5.4,
# save output, run through verifier, print results.

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <subdirectory> [reasoning_effort]"
  echo "  reasoning_effort: low (default), medium, high"
  echo "Example: $0 conway99 high"
  exit 1
fi

SUBDIR="$1"
REASONING="${2:-low}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROBLEM_DIR="$SCRIPT_DIR/$SUBDIR"
PROMPT_FILE="$PROBLEM_DIR/prompt.tex"
OUTPUT_DIR="$PROBLEM_DIR/model_output"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
LEAN_VERIFIER="$PROBLEM_DIR/verifier.lean"
USE_LEAN=false
if [[ -f "$LEAN_VERIFIER" ]]; then
  USE_LEAN=true
  OUTPUT_FILE="$OUTPUT_DIR/gpt54_${REASONING}_${TIMESTAMP}.lean"
else
  OUTPUT_FILE="$OUTPUT_DIR/gpt54_${REASONING}_${TIMESTAMP}.py"
fi

missing_keys_message() {
  echo "Email paul@alignedhq.ai for the .secrets.local file with the appropriate keys."
}

# Load API keys from .secrets.local if present
if [[ -f "$SCRIPT_DIR/.secrets.local" ]]; then
  # shellcheck disable=SC1091
  source "$SCRIPT_DIR/.secrets.local"
fi

API_KEY="${OPENAI_KEY:-}"
if [[ -z "$API_KEY" ]]; then
  missing_keys_message
  exit 1
fi

if [[ "$USE_LEAN" == true ]]; then
  LEAN_API_KEY="${LEAN_SERVER_API_KEY:-}"
  if [[ -z "$LEAN_API_KEY" ]]; then
    missing_keys_message
    exit 1
  fi
fi

if [[ ! -f "$PROMPT_FILE" ]]; then
  echo "ERROR: $PROMPT_FILE not found"
  exit 1
fi

mkdir -p "$OUTPUT_DIR"

# Read prompt and escape for JSON
PROMPT_CONTENT=$(python3 -c "
import json
with open('$PROMPT_FILE') as f:
    content = f.read()
print(json.dumps(content))
")

echo "=== Running $SUBDIR/prompt.tex through GPT-5.4 (reasoning: $REASONING) ==="

# Stream response, printing thinking tokens live to stdout
CONTENT_FILE=$(mktemp)
curl -s -N \
  "https://api.openai.com/v1/chat/completions" \
  -H "Authorization: Bearer $API_KEY" \
  -H "Content-Type: application/json" \
  -d "{
    \"model\": \"gpt-5.4\",
    \"messages\": [{\"role\": \"user\", \"content\": $PROMPT_CONTENT}],
    \"reasoning_effort\": \"$REASONING\",
    \"max_completion_tokens\": 65000,
    \"stream\": true,
    \"stream_options\": {\"include_usage\": true}
  }" | python3 -u -c "
import json, sys

content_parts = []
in_reasoning = False
in_content = False
usage = None
error_lines = []

for raw_line in sys.stdin:
    line = raw_line.strip()
    if not line.startswith('data: '):
        if line:
            error_lines.append(line)
        continue
    payload = line[6:]
    if payload == '[DONE]':
        break
    try:
        chunk = json.loads(payload)
        if 'usage' in chunk and chunk['usage']:
            usage = chunk['usage']
        if not chunk.get('choices'):
            continue
        delta = chunk['choices'][0].get('delta', {})

        reasoning_text = delta.get('reasoning_content') or delta.get('reasoning', {}).get('content', '') if isinstance(delta.get('reasoning'), dict) else delta.get('reasoning_content', '')
        if reasoning_text:
            if not in_reasoning:
                print('\n\033[2m=== THINKING ===', flush=True)
                in_reasoning = True
            print(reasoning_text, end='', flush=True, file=sys.stdout)

        if 'content' in delta and delta['content']:
            if in_reasoning and not in_content:
                print('\n=== END THINKING ===\033[0m\n', flush=True)
                in_content = True
            content_parts.append(delta['content'])
    except (json.JSONDecodeError, KeyError, IndexError):
        continue

if in_reasoning and not in_content:
    print('\n=== END THINKING ===\033[0m\n', flush=True)

if not content_parts:
    raw = '\n'.join(error_lines)
    try:
        err = json.loads(raw)
        print('API ERROR: ' + json.dumps(err.get('error', err)), file=sys.stderr)
    except (json.JSONDecodeError, ValueError):
        print('API ERROR: ' + raw[:500], file=sys.stderr)
    sys.exit(1)

if usage:
    cd = usage.get('completion_tokens_details', {}) or {}
    r = cd.get('reasoning_tokens', 'N/A')
    c = usage.get('completion_tokens', 'N/A')
    p = usage.get('prompt_tokens', 'N/A')
    print(f'\nTOKENS: prompt={p}  completion={c}  reasoning={r}', file=sys.stderr)

with open('$CONTENT_FILE', 'w') as f:
    f.write(''.join(content_parts))
"

MODEL_OUTPUT=$(cat "$CONTENT_FILE")
rm -f "$CONTENT_FILE"

if [[ -z "$MODEL_OUTPUT" ]]; then
  echo "ERROR: No content received from API"
  exit 1
fi

echo "$MODEL_OUTPUT" > "$OUTPUT_FILE"
echo "=== Saved to $OUTPUT_FILE ==="

echo ""
echo "=== MODEL OUTPUT (last 30 lines) ==="
echo "$MODEL_OUTPUT" | tail -30

echo ""
echo "=== VERIFIER OUTPUT ==="
cd "$PROBLEM_DIR"

if [[ "$USE_LEAN" == true ]]; then
  LEAN_SERVER_URL="https://open-prism-lean-server-967951501435.us-central1.run.app"

  VERIFIER_LEAN_CONTENT=$(cat "$LEAN_VERIFIER")
  FULL_CODE="${VERIFIER_LEAN_CONTENT}

namespace VerifierCheck

${MODEL_OUTPUT}

end VerifierCheck"

  echo "Sending proof to Lean server for verification..."
  RESULT=$(curl -s -X POST "$LEAN_SERVER_URL/api/check" \
    -H "Content-Type: application/json" \
    -H "Authorization: Bearer $LEAN_API_KEY" \
    -d "$(jq -n --arg code "$FULL_CODE" '{
      snippets: [{id: "check-1", code: $code}],
      timeout: 300,
      reuse: true
    }')")

  ERROR_COUNT=$(echo "$RESULT" | jq '[.results[0].response.messages // [] | .[] | select(.severity == "error")] | length')
  SORRY_COUNT=$(echo "$RESULT" | jq '.results[0].response.sorries // [] | length')
  SERVER_ERROR=$(echo "$RESULT" | jq -r '.results[0].error // empty')
  CHECK_TIME=$(echo "$RESULT" | jq -r '.results[0].time // "?"')

  if [[ -n "$SERVER_ERROR" ]]; then
    echo "{\"status\": \"FAIL\", \"message\": \"Lean server error: $SERVER_ERROR\"}"
    exit 1
  elif [[ "$ERROR_COUNT" -eq 0 ]] && [[ "$SORRY_COUNT" -eq 0 ]]; then
    echo "{\"status\": \"PASS\", \"message\": \"Proof valid (${CHECK_TIME}s)\"}"
  else
    echo "{\"status\": \"FAIL\", \"message\": \"Proof invalid: $ERROR_COUNT error(s), $SORRY_COUNT sorry(ies) (${CHECK_TIME}s)\"}"
    echo "$RESULT" | jq '.results[0].response.messages // []'
    exit 1
  fi
else
  VERIFIER_TMPFILE=$(mktemp)
  echo "$MODEL_OUTPUT" | python3 verifier.py >"$VERIFIER_TMPFILE" 2>&1 &
  VERIFIER_PID=$!

  SECONDS=0
  while kill -0 "$VERIFIER_PID" 2>/dev/null; do
    if [[ $SECONDS -ge 600 ]]; then
      kill "$VERIFIER_PID" 2>/dev/null || true
      wait "$VERIFIER_PID" 2>/dev/null || true
      echo "TIMEOUT: verifier exceeded 10 minute limit"
      rm -f "$VERIFIER_TMPFILE"
      exit 1
    fi
    sleep 1
  done
  wait "$VERIFIER_PID" 2>/dev/null || true
  cat "$VERIFIER_TMPFILE"
  rm -f "$VERIFIER_TMPFILE"
fi
