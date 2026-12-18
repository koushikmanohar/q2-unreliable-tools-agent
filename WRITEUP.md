# Q2 Write-up — Agent With Unreliable Tools

## Architecture and tool selection
The agent follows a ReAct-style loop and records structured `thought`, `action`, `action_input`, tool result, `verification`, `recovery`, `self_correction`, `verification_rerun`, `corrected_draft`, `verification_after_rerun`, and `termination` events. Tool choice is intent-driven: arithmetic language selects the calculator; policy and employment questions select the Q1 corpus lookup; unit conversion language selects the converter. Combined questions can select multiple tools. The loop ends when the selected actions are complete and verification/correction has run, or when the safety step budget is reached.

## Tools and reliability simulation
Three tools are provided: a safe arithmetic calculator, a lookup over the preserved Q1 Markdown corpus, and a unit converter. A seeded fault-injection interface simulates (1) timeout, (2) explicit error, and (3) plausible but wrong output. Timeout and explicit errors trigger a retry. Plausible wrong output is more difficult because the tool reports `status: "ok"`; it must be caught by independent verification rather than exception handling.

## Verification and self-correction
Verification is a separate pass in `verifier.py`, independent of answer composition.
1. **Deterministic evidence guards** always run first: they reject non-`ok` statuses, explicit `[fabricated tool output]` markers, missing corpus sources, ungrounded `INR` currency figures not present in cited `q1_corpus/` files, and mismatched `calculator` or `unit_converter` outputs.
2. **Independent LLM verification** runs next in `auto` mode using the first available provider: Google Gemini API (`GEMINI_API_KEY`, default `gemini-3.5-flash-lite`), local Ollama (`OLLAMA_MODEL`, default `qwen2.5:1.5b`), or OpenAI-compatible API (`OPENAI_API_KEY`). Gemini reads the key only from the environment and never exposes it in URLs, traces, or error messages.
3. **Deterministic fallback** runs if no LLM provider is available or `--no-llm` is passed, clearly labeled with `method: "deterministic_fallback"`.

If verification fails, the agent logs `rejection_reason` and `correction_attempted: true`, reruns the affected tool without fault injection, regenerates the draft from the corrected evidence, records `verification_changed_answer`, and runs a second independent verification pass stored in `verification_after_rerun` and `final_verification_result`.

## Evaluation
Run `python run.py --evaluate`. Six cases are recorded in `outputs/agent_eval.csv` and `traces/`: two simple, two multi-tool, one timeout-injected, and one plausible-wrong-injected. Every trace logs `verification_method`, `rejection_reason`, `correction_attempted`, `correction_rerun_tool`, `verification_changed_answer`, and `final_verification_result`.

## Example correction trace
The `failure_plausible_wrong` case injects a fabricated per-diem result (`INR 99,000 per day. [fabricated tool output]`) with `status: "ok"`. The verifier rejects it (both via explicit fabrication guard and independent corpus currency grounding check), triggers a rerun of `q1_lookup`, replaces the draft with real Q1 corpus excerpts, and re-verifies the corrected draft.

## Reliability and limitations
Deterministic guards catch marked fabrication, ungrounded `INR` figures, and math/unit mismatches, but arbitrary unmarked false prose claims require a strong LLM verifier or independent authoritative sources. Small local models can still make reasoning errors; inspect actual traces and `method` fields before reporting results. Never claim Gemini verification ran unless `GEMINI_API_KEY` was configured and the trace shows `"method": "gemini"`.
