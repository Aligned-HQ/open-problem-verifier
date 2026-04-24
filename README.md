# open-problem-verifier

A benchmark harness for testing whether LLMs can solve open mathematical and
computational problems. Each problem is a self-contained directory with a
LaTeX prompt fed verbatim to the model, and a verifier that rigorously checks
the model's output.

Built for researchers and experts who want to author new prompts and
verifiers, and evaluate model performance on them.

## Pipeline

```
prompt.tex  ──▶  LLM API  ──▶  model_output/*.py  ──▶  verifier.py  ──▶  {status, message}
```

## Repo layout

```
open-problem-verifier/
├── run_gpt54.sh              # runs a prompt through GPT-5.4, pipes to verifier
├── .secrets.local.example    # template for API keys
├── conway99/                 # sample project (Conway's 99-graph problem)
│   ├── prompt.tex
│   ├── verifier.py
│   └── model_output/         # timestamped responses land here
└── README.md
```

## Setup

1. Copy the secrets template and fill in your keys:
   ```bash
   cp .secrets.local.example .secrets.local
   # edit .secrets.local
   ```
   If you don't have the keys, email paul@alignedhq.ai.

2. Install Python dependencies for the verifier you want to run. The sample
   Conway99 verifier needs only `numpy`.

## Run

```bash
./run_gpt54.sh <problem_dir> [reasoning_effort]
# example:
./run_gpt54.sh conway99 high
```

`reasoning_effort` is one of `low` (default), `medium`, `high`.

## Writing a new problem

Each problem is a directory at the repo root containing:

| File           | Purpose                                                   |
| -------------- | --------------------------------------------------------- |
| `prompt.tex`   | The full problem spec — fed verbatim to the LLM.          |
| `verifier.py`  | Reads model output from stdin, prints JSON PASS/FAIL.     |
| `verifier.lean`| *(optional)* Lean 4 proof checker — sent to Lean server.  |

### Verifier contract (Python)

1. Read raw model output from stdin.
2. Extract Python code from markdown fences if present, then execute it and
   capture stdout.
3. Parse the solution out of the captured output.
4. Run domain-specific checks.
5. Print `{"status": "PASS"|"FAIL", "message": "..."}` to stdout.
6. Exit 0 on PASS, non-zero on FAIL.

### Verifier contract (Lean)

If a `verifier.lean` file is present, the runner concatenates it with the
model's output inside a `VerifierCheck` namespace and sends the combined
source to a hosted Lean server for checking. The run passes iff Lean reports
zero errors and zero `sorry`s.

## Conventions

- Python verifiers use only `numpy` + stdlib — avoid heavy dependencies.
- Tolerance thresholds in verifiers are locked constants; don't relax them.
- Model outputs are never overwritten; each run writes a new timestamped file.
- Prompts include the exact verification procedure so the model knows what
  will be checked.
