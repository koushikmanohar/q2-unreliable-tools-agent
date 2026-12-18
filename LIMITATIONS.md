# Limitations
- Corpus retrieval is lightweight keyword matching, not a production vector database.
- Gemini verification requires `GEMINI_API_KEY` to be configured in the environment (and OpenAI requires `OPENAI_API_KEY`). If neither is set and local Ollama is unreachable, the verifier falls back to deterministic checks and records `method: "deterministic_fallback"`.
- Small local Ollama models (e.g., `qwen2.5:1.5b`) can still make reasoning mistakes on multi-step verification prompts; deterministic evidence checks remain active alongside the LLM call.
- Deterministic currency grounding catches ungrounded `INR` figures and explicit fabrication markers, but cannot detect arbitrary unmarked false prose claims without an LLM or independent authoritative source.
- Natural-language answer correctness is not automatically scored against a full gold dataset.
- One retry is used; production systems need backoff, circuit breakers, budgets, and human escalation.
