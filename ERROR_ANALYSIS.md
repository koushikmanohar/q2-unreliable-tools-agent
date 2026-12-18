# Error Analysis
- Timeout: tool returns no usable response; agent records `recovery` and `retry` and retries once.
- Explicit error: malformed/failed response is recorded and retried once.
- Plausible wrong result: tool reports `status: "ok"`, so ordinary exception handling cannot detect it; independent verification (deterministic guards + separate LLM call) is required to reject it, rerun the affected tool without fault injection, and regenerate the answer.
- Expression extraction bug (fixed): previously `_extract_expression` pulled the first two numbers from the entire sentence, causing `multi_convert` ("Convert 12 km to miles and calculate 12 plus 8.") to evaluate `12 + 12 = 24`. It now scopes to the arithmetic clause (`12 + 8 = 20`).
- Retrieval truncation bug (fixed): previously `q1_lookup` returned the first 3 keyword-matched lines, dropping the continuation line with `INR 40,000` in `memo_2024_08.md` and the `Lead / Manager | 90 days` row in `notice_periods.md`. It now uses rarity-weighted line scoring and includes wrapped continuation lines.
- The evaluation traces must always be inspected directly before claiming success.
