# Q2 — Agent With Unreliable Tools: Verification & Self-Correction

## Run
```bash
python -m pip install -r requirements.txt
python run.py
```
For the required six-query evaluation:
```bash
python run.py --evaluate
```
To explicitly disable LLM verification (deterministic guard + fallback only):
```bash
python run.py --evaluate --no-llm
```
For one query:
```bash
python run.py --question "What is the current international travel per diem?"
```

## Independent LLM verification
`verifier.py` always runs independent deterministic evidence checks first (rejecting non-`ok` statuses, explicit fabricated output markers, missing corpus sources, ungrounded `INR` amounts, and mismatched calculator/unit-converter outputs).

After deterministic guards pass, the verifier runs a separate independent LLM call in `auto` mode using the first available provider:
1. **Google Gemini API** (reads `GEMINI_API_KEY` from the environment; defaults to `GEMINI_MODEL=gemini-3.5-flash-lite`). Uses the official `google-genai` SDK when installed, or the official Gemini REST endpoint with the `x-goog-api-key` header (never placed in the URL or logs).
2. **Local Ollama** (defaults to `OLLAMA_MODEL=qwen2.5:1.5b` at `http://localhost:11434/api/chat`; override with `OLLAMA_URL`).
3. **OpenAI-compatible endpoint** (reads `OPENAI_API_KEY`, optional `OPENAI_MODEL` / `OPENAI_BASE_URL`).
4. **Deterministic fallback** (if no LLM provider is available or `--no-llm` is passed).

Set `VERIFIER_PROVIDER` to `gemini`, `ollama`, `openai`, `deterministic`, or `auto` (default) to force a specific mode. Never hardcode or commit API keys. Do not describe a deterministic fallback run as an LLM-verification run.

Example (PowerShell):
```powershell
$env:GEMINI_API_KEY = "your_key_here"
python run.py --evaluate
```

## Tools
1. Calculator (safe arithmetic AST evaluator).
2. Q1 corpus lookup (uses the six Markdown documents copied into `q1_corpus/`).
3. Unit converter (km-to-miles and Celsius-to-Fahrenheit).

## Fault injection & trace logging
`tools.py` simulates timeout, explicit error, and plausible-but-wrong values. `run.py --evaluate` runs all six test cases and writes:
- `outputs/agent_eval.csv`
- `traces/<query_id>.json` containing full `events` plus top-level `verification_method`, `rejection_reason`, `correction_attempted`, `correction_rerun_tool`, `verification_changed_answer`, and `final_verification_result`.

## Important
The Q1 corpus files are preserved copies for retrieval reuse. The tool lookup is a lightweight keyword retrieval implementation, not a production-grade vector database.
