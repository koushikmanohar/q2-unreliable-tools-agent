import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path


SYSTEM_PROMPT = (
    "You are an independent verification agent. "
    "You did not produce the draft. Be skeptical. "
    "Never invent evidence. Verify every claim against the actual tool evidence "
    "and independently re-check arithmetic and unit conversions from the question. "
    "Do not trust a tool merely because its status is ok. "
    "Return JSON only with keys: passed (boolean), reason (string), "
    "affected_tool (string or null)."
)


class Verifier:
    """Independent verification using deterministic guards plus Gemini, Ollama, OpenAI, or fallback."""

    def __init__(self, corpus_dir=None):
        self.corpus_dir = Path(corpus_dir) if corpus_dir else Path(__file__).parent / "q1_corpus"

    def _sanitize_error(self, message, secrets=()):
        text = str(message)
        for secret in secrets:
            if secret:
                text = text.replace(secret, "[REDACTED]")
        return text

    def _parse_verdict(self, raw, method, model=None):
        text = (raw or "").strip()
        if not text:
            raise ValueError(f"{method} verifier returned an empty response.")

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", text, re.S)
            if not match:
                raise ValueError(f"No JSON object in {method} response.")
            data = json.loads(match.group(0))

        if not isinstance(data, dict) or not isinstance(data.get("passed"), bool):
            raise ValueError(f"{method} verifier response has no valid 'passed' boolean.")

        affected = data.get("affected_tool")
        if affected is not None and not isinstance(affected, str):
            affected = str(affected)

        reason = str(data.get("reason") or "").strip() or (
            f"Verified by {method}." if data["passed"] else f"Rejected by {method}."
        )

        verdict = {
            "passed": data["passed"],
            "reason": reason,
            "affected_tool": affected,
            "method": method,
        }
        if model:
            verdict["model"] = model
        return verdict

    def _build_prompt(self, question, draft, evidence):
        return {
            "question": question,
            "draft_answer": draft,
            "tool_evidence": evidence,
            "task": (
                "Independently verify the draft answer. Check arithmetic directly "
                "against the original question (not just the tool's expression), "
                "check unit conversions, check internal consistency, and verify that "
                "every factual claim is supported by the actual returned tool evidence. "
                "Compare numerical claims with source excerpts. "
                "Do not trust a tool merely because its status is ok. "
                "If evidence is fabricated, insufficient, wrong, or contradictory, fail. "
                "Return JSON only with keys: passed (boolean), "
                "reason (string), affected_tool (string or null)."
            ),
        }

    def _check_currency_grounding(self, answer, sources):
        """Ensure any INR currency amounts claimed by q1_lookup appear in cited corpus files."""
        claimed_amounts = re.findall(r"inr\s*([\d,]+(?:\.\d+)?)", answer, flags=re.I)
        if not claimed_amounts or not self.corpus_dir.exists():
            return None

        source_texts = []
        for source in sources:
            safe_name = Path(str(source)).name
            path = self.corpus_dir / safe_name
            if path.is_file():
                source_texts.append(path.read_text(encoding="utf-8").lower())

        if not source_texts:
            return {
                "passed": False,
                "reason": "Cited corpus source files could not be read for independent verification.",
                "affected_tool": "q1_lookup",
                "method": "deterministic_guard",
            }

        combined = "\n".join(source_texts)
        normalized_combined = combined.replace(",", "")
        unsupported = []
        for amt in claimed_amounts:
            amt_lower = amt.lower()
            amt_norm = amt_lower.replace(",", "")
            if amt_lower not in combined and amt_norm not in normalized_combined:
                unsupported.append(f"INR {amt}")

        if unsupported:
            return {
                "passed": False,
                "reason": (
                    "Deterministic guard rejected unsupported currency figure(s) "
                    f"({', '.join(unsupported)}) not found in cited corpus sources."
                ),
                "affected_tool": "q1_lookup",
                "method": "deterministic_guard",
            }
        return None

    def _check_evidence(self, evidence, question=None, draft=None):
        """
        Deterministic checks that run independently of the LLM.
        Fabricated, ungrounded, or mathematically inconsistent tool outputs must fail.
        """
        if not evidence:
            return {
                "passed": False,
                "reason": "No usable tool evidence was returned to verify.",
                "affected_tool": None,
                "method": "deterministic_guard",
            }

        for item in evidence:
            tool = item.get("tool")
            answer = str(item.get("answer", ""))

            # Reject non-ok tool statuses that slipped into evidence.
            if item.get("status") != "ok":
                return {
                    "passed": False,
                    "reason": f"Tool '{tool}' evidence has non-ok status '{item.get('status')}'.",
                    "affected_tool": tool,
                    "method": "deterministic_guard",
                }

            # Reject explicitly injected fabricated tool output.
            if "[fabricated tool output]" in answer.lower():
                return {
                    "passed": False,
                    "reason": (
                        "Deterministic guard rejected explicitly fabricated "
                        "tool output, regardless of tool status or LLM verdict."
                    ),
                    "affected_tool": tool,
                    "method": "deterministic_guard",
                }

            # A corpus lookup must provide source references and grounded INR amounts.
            if tool == "q1_lookup":
                sources = item.get("sources")
                is_abstention = "no supporting passage found" in answer.lower()
                if not sources and not is_abstention:
                    return {
                        "passed": False,
                        "reason": "Corpus lookup returned no supporting sources.",
                        "affected_tool": "q1_lookup",
                        "method": "deterministic_guard",
                    }
                if sources:
                    grounding_failure = self._check_currency_grounding(answer, sources)
                    if grounding_failure:
                        return grounding_failure

            # Independently recompute calculator results.
            if tool == "calculator":
                try:
                    from tools import safe_eval

                    expected = safe_eval(item.get("expression", "0"))
                    actual = float(item.get("value", 0))

                    if abs(actual - float(expected)) > 1e-9:
                        return {
                            "passed": False,
                            "reason": (
                                "Calculator output conflicts with "
                                "independent recomputation."
                            ),
                            "affected_tool": "calculator",
                            "method": "deterministic_guard",
                        }

                except Exception as error:
                    return {
                        "passed": False,
                        "reason": f"Calculator evidence could not be verified: {error}",
                        "affected_tool": "calculator",
                        "method": "deterministic_guard",
                    }

            # Independently recompute supported unit conversions.
            if tool == "unit_converter":
                m_km = re.search(
                    r"(-?\d+(?:\.\d+)?)\s*km\s*=\s*(-?\d+(?:\.\d+)?)\s*miles",
                    answer,
                    flags=re.I,
                )
                if m_km:
                    expected = float(m_km.group(1)) * 0.621371
                    actual = float(m_km.group(2))
                    if abs(actual - expected) > 1e-2:
                        return {
                            "passed": False,
                            "reason": (
                                "Unit converter km-to-miles output conflicts with "
                                "independent recomputation."
                            ),
                            "affected_tool": "unit_converter",
                            "method": "deterministic_guard",
                        }

                m_temp = re.search(
                    r"(-?\d+(?:\.\d+)?)\s*C\s*=\s*(-?\d+(?:\.\d+)?)\s*F",
                    answer,
                    flags=re.I,
                )
                if m_temp:
                    expected = float(m_temp.group(1)) * 9 / 5 + 32
                    actual = float(m_temp.group(2))
                    if abs(actual - expected) > 1e-2:
                        return {
                            "passed": False,
                            "reason": (
                                "Unit converter Celsius-to-Fahrenheit output conflicts "
                                "with independent recomputation."
                            ),
                            "affected_tool": "unit_converter",
                            "method": "deterministic_guard",
                        }

        return None

    def _verify_with_gemini(self, question, draft, evidence):
        """Run an independent verification call using Google Gemini API."""
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

        model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
        if model.startswith("models/"):
            model = model[len("models/"):]
        prompt_text = json.dumps(self._build_prompt(question, draft, evidence))

        # Prefer the official google-genai SDK when installed.
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            genai = None
            types = None

        if genai is not None and types is not None:
            try:
                client = genai.Client(api_key=api_key)
                response = client.models.generate_content(
                    model=model,
                    contents=prompt_text,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        temperature=0,
                        response_mime_type="application/json",
                    ),
                )
                raw = getattr(response, "text", None) or ""
                return self._parse_verdict(raw, method="gemini", model=model)
            except Exception as error:
                raise RuntimeError(self._sanitize_error(error, (api_key,))) from None

        # Stdlib REST fallback against the official Gemini generateContent endpoint.
        # Pass the key in the x-goog-api-key header (never in the URL).
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "systemInstruction": {
                "parts": [{"text": SYSTEM_PROMPT}],
            },
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": prompt_text}],
                }
            ],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "OBJECT",
                    "properties": {
                        "passed": {"type": "BOOLEAN"},
                        "reason": {"type": "STRING"},
                        "affected_tool": {"type": "STRING", "nullable": True},
                    },
                    "required": ["passed", "reason", "affected_tool"],
                },
            },
        }
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as http_error:
            detail = ""
            try:
                detail = http_error.read().decode("utf-8", errors="replace")[:800]
            except Exception:
                detail = str(http_error)
            raise RuntimeError(
                f"HTTP {http_error.code}: {self._sanitize_error(detail, (api_key,))}"
            ) from None
        except Exception as error:
            raise RuntimeError(self._sanitize_error(error, (api_key,))) from None

        candidates = result.get("candidates") or []
        if not candidates:
            raise ValueError("Gemini response contained no candidates.")
        parts = candidates[0].get("content", {}).get("parts") or []
        raw = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        return self._parse_verdict(raw, method="gemini", model=model)

    def _verify_with_ollama(self, question, draft, evidence):
        """Run an independent verification call using a local Ollama server."""
        model = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b")
        url = os.getenv("OLLAMA_URL", "http://localhost:11434/api/chat")
        prompt = self._build_prompt(question, draft, evidence)

        payload = {
            "model": model,
            "stream": False,
            "format": "json",
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(prompt)},
            ],
            "options": {"temperature": 0},
        }

        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with urllib.request.urlopen(request, timeout=90) as response:
            result = json.loads(response.read().decode("utf-8"))

        raw = result["message"]["content"]
        return self._parse_verdict(raw, method="ollama", model=model)

    def _verify_with_openai(self, question, draft, evidence):
        """Optional OpenAI-compatible verification call."""
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if not key:
            raise RuntimeError("OPENAI_API_KEY environment variable is not set.")

        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        try:
            from openai import OpenAI

            client = OpenAI(
                api_key=key,
                base_url=os.getenv("OPENAI_BASE_URL") or None,
            )

            response = client.chat.completions.create(
                model=model,
                temperature=0,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": json.dumps(self._build_prompt(question, draft, evidence)),
                    },
                ],
            )
            raw = response.choices[0].message.content
            return self._parse_verdict(raw, method="openai", model=model)
        except Exception as error:
            raise RuntimeError(self._sanitize_error(error, (key,))) from None

    def verify(self, question, draft, evidence, use_llm=True):
        # Always run deterministic evidence checks before trusting an LLM or tool status.
        guard_result = self._check_evidence(evidence, question=question, draft=draft)
        if guard_result:
            return guard_result

        if not use_llm:
            return {
                "passed": True,
                "reason": "Independent deterministic evidence checks passed.",
                "affected_tool": None,
                "method": "deterministic_fallback",
                "note": "LLM verification disabled.",
            }

        provider_pref = os.getenv("VERIFIER_PROVIDER", "auto").strip().lower()
        if provider_pref == "deterministic":
            return {
                "passed": True,
                "reason": "Independent deterministic evidence checks passed.",
                "affected_tool": None,
                "method": "deterministic_fallback",
                "note": "VERIFIER_PROVIDER set to deterministic.",
            }

        if provider_pref in ("gemini", "ollama", "openai"):
            providers = [provider_pref]
        else:
            providers = ["gemini", "ollama", "openai"]

        notes = []
        for provider in providers:
            if provider == "gemini":
                if not os.getenv("GEMINI_API_KEY", "").strip():
                    msg = "Gemini verification failed: GEMINI_API_KEY environment variable is not set."
                    if provider_pref == "gemini":
                        print(f"[Verifier ERROR] {msg}", file=sys.stderr)
                        raise RuntimeError(msg)
                    notes.append("Gemini skipped: GEMINI_API_KEY not set.")
                    continue
                try:
                    verdict = self._verify_with_gemini(question, draft, evidence)
                    if notes:
                        verdict["fallback_notes"] = notes
                    return verdict
                except Exception as error:
                    safe_error = self._sanitize_error(error, (os.getenv("GEMINI_API_KEY", "").strip(),))
                    msg = f"Gemini verification failed: {safe_error}"
                    print(f"[Verifier ERROR] {msg}", file=sys.stderr)
                    if provider_pref == "gemini":
                        raise RuntimeError(msg) from None
                    notes.append(msg)

            elif provider == "ollama":
                try:
                    verdict = self._verify_with_ollama(question, draft, evidence)
                    if notes:
                        verdict["fallback_notes"] = notes
                    return verdict
                except Exception as error:
                    notes.append(f"Ollama verification failed: {error}")

            elif provider == "openai":
                if not os.getenv("OPENAI_API_KEY", "").strip():
                    notes.append("OpenAI skipped: OPENAI_API_KEY not set.")
                    continue
                try:
                    verdict = self._verify_with_openai(question, draft, evidence)
                    if notes:
                        verdict["fallback_notes"] = notes
                    return verdict
                except Exception as error:
                    notes.append(f"OpenAI verification failed: {error}")

        # Deterministic fallback when no LLM provider succeeded.
        return {
            "passed": True,
            "reason": "Independent deterministic evidence checks passed.",
            "affected_tool": None,
            "method": "deterministic_fallback",
            "note": "; ".join(notes) if notes else "No LLM verifier configured.",
        }
