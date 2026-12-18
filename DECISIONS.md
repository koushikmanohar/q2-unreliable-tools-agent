# Decisions
- Used a ReAct-style event trace with explicit thought/action/action_input records plus top-level verification summary fields (`verification_method`, `rejection_reason`, `correction_attempted`, `correction_rerun_tool`, `final_verification_result`).
- Selected tools by query intent rather than a hard-coded universal sequence.
- Kept tools independent and added controlled fault injection for timeout, error, and plausible-wrong outputs.
- Used a separate verifier module (`verifier.py`) with independent deterministic evidence guards plus Google Gemini API (`GEMINI_API_KEY`), local Ollama, optional OpenAI-compatible API, and deterministic fallback.
- Passed the Gemini API key only via environment variable (`x-goog-api-key` header in REST mode) and sanitized error strings so secrets are never logged.
- Narrowed arithmetic extraction to the arithmetic clause so multi-tool queries (e.g., conversion + calculation) do not consume numbers from earlier clauses.
- Used a bounded step budget as a safety guard, with normal termination after planned actions and verification.
- Reused Q1 corpus documents unchanged by keeping them in `q1_corpus/`.
