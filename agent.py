import json, re, time, random
from pathlib import Path
from tools import ToolSuite
from verifier import Verifier

class ReActAgent:
    def __init__(self, seed=7, max_steps=8, llm_verification=True):
        self.tools = ToolSuite(seed=seed)
        self.verifier = Verifier()
        self.max_steps = max_steps
        self.llm_verification = llm_verification

    def _plan(self, question, history):
        q = question.lower()
        # Dynamic selection: choose tools from the user's intent, not a fixed sequence.
        actions = []
        if any(w in q for w in ["calculate", "plus", "add", "multiply", "times", "percent", "sum", "total"]):
            actions.append(("calculator", {"expression": self._extract_expression(question)}))
        if any(w in q for w in ["policy", "per diem", "equipment", "notice", "contractor", "laptop", "parental", "receipt", "travel", "director"]):
            actions.append(("q1_lookup", {"query": question}))
        if any(w in q for w in ["convert", "celsius", "fahrenheit", "km", "miles", "kilomet"]):
            actions.append(("unit_converter", {"query": question}))
        if not actions:
            actions.append(("q1_lookup", {"query": question}))
        # If query combines arithmetic with policy, use both tools.
        return actions

    def _extract_expression(self, q):
        ql = q.lower()
        # Narrow to the arithmetic clause so numbers from earlier tool clauses (e.g. unit conversion) are skipped.
        clause = ql
        if "calculate" in ql:
            clause = ql.split("calculate", 1)[1]
        else:
            m = re.search(
                r"(-?\d+(?:\.\d+)?)\s*(?:plus|add|minus|subtract|times|multiply|product|percent)(?:\s+of)?\s*(-?\d+(?:\.\d+)?)",
                ql,
            )
            if m:
                clause = m.group(0)
        nums = re.findall(r"-?\d+(?:\.\d+)?", clause)
        if len(nums) >= 2:
            a, b = nums[0], nums[1]
            if "multiply" in clause or "times" in clause or "product" in clause:
                return f"{a} * {b}"
            if "percent" in clause:
                return f"{a} * {b} / 100"
            if "minus" in clause or "subtract" in clause or "difference" in clause:
                return f"{a} - {b}"
            return f"{a} + {b}"
        return nums[0] if nums else "0"

    def run(self, question, inject=None):
        trace = {
            "question": question,
            "events": [],
            "final_answer": "",
            "verification_changed_answer": False,
            "verification_method": None,
            "rejection_reason": None,
            "correction_attempted": False,
            "correction_rerun_tool": None,
            "final_verification_result": None,
        }
        actions = self._plan(question, [])
        evidence = []
        for name, payload in actions:
            if len(trace["events"]) >= self.max_steps:
                trace["events"].append({"type":"termination","reason":"maximum safety step budget reached"})
                break
            trace["events"].append({"type":"thought","content":f"Select {name} because it is relevant to the query."})
            result = self.tools.call(name, payload, inject=inject if name == (inject or {}).get("tool") else None)
            trace["events"].append({"type":"action","tool":name,"action_input":payload,"result":result})
            if result.get("status") == "ok":
                evidence.append({"tool":name, **result})
            elif result.get("status") in ("timeout","error"):
                trace["events"].append({"type":"recovery","tool":name,"reason":result.get("status")})
                retry = self.tools.call(name, payload, inject=None)
                trace["events"].append({"type":"retry","tool":name,"result":retry})
                if retry.get("status") == "ok":
                    evidence.append({"tool":name, **retry})
        draft = self._compose(question, evidence)
        trace["events"].append({"type":"draft","answer":draft,"evidence":evidence})
        verdict = self.verifier.verify(question, draft, evidence, use_llm=self.llm_verification)
        trace["events"].append({"type":"verification","result":verdict})
        trace["verification_method"] = verdict.get("method")
        final_verdict = verdict
        if not verdict["passed"]:
            trace["rejection_reason"] = verdict.get("reason")
            trace["correction_attempted"] = True
            trace["events"].append({"type":"self_correction","reason":verdict["reason"]})
            # Re-run the affected tool without fault injection; do not blindly trust a plausible result.
            affected = verdict.get("affected_tool")
            action_names = [n for n, _ in actions]
            if (not affected or affected not in action_names) and len(action_names) == 1:
                affected = action_names[0]
            if affected and affected in action_names:
                trace["correction_rerun_tool"] = affected
                payload = next((p for n, p in actions if n == affected), {})
                rerun = self.tools.call(affected, payload, inject=None)
                trace["events"].append({"type":"verification_rerun","tool":affected,"result":rerun})
                if rerun.get("status") == "ok":
                    evidence = [e for e in evidence if e.get("tool") != affected] + [{"tool":affected, **rerun}]
                    corrected = self._compose(question, evidence)
                    trace["events"].append({"type":"corrected_draft","answer":corrected})
                    trace["verification_changed_answer"] = corrected != draft
                    draft = corrected
                    second = self.verifier.verify(question, draft, evidence, use_llm=self.llm_verification)
                    trace["events"].append({"type":"verification_after_rerun","result":second})
                    final_verdict = second
            else:
                trace["events"].append({
                    "type": "verification_rerun_skipped",
                    "reason": f"Could not uniquely identify affected tool from verdict ({verdict.get('affected_tool')!r}).",
                })
        trace["final_verification_result"] = final_verdict
        trace["final_answer"] = draft
        trace["events"].append({"type":"termination","reason":"answer produced and verification pass completed or correction attempted"})
        return trace

    def _compose(self, question, evidence):
        if not evidence:
            return "I cannot answer reliably because no tool returned usable evidence."
        chunks = []
        for e in evidence:
            if e["tool"] == "q1_lookup":
                chunks.append(e.get("answer", ""))
            elif e["tool"] == "calculator":
                chunks.append(f"Calculated result: {e.get('value')}")
            elif e["tool"] == "unit_converter":
                chunks.append(e.get("answer", ""))
        return " ".join(x for x in chunks if x).strip()
