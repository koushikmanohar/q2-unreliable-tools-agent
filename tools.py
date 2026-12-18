import ast, operator, re, time
from pathlib import Path

OPS = {ast.Add:operator.add, ast.Sub:operator.sub, ast.Mult:operator.mul, ast.Div:operator.truediv, ast.Pow:operator.pow, ast.USub:operator.neg}
def safe_eval(expr):
    node = ast.parse(expr, mode="eval")
    def walk(n):
        if isinstance(n, ast.Expression): return walk(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value,(int,float)): return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in OPS: return OPS[type(n.op)](walk(n.left),walk(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS: return OPS[type(n.op)](walk(n.operand))
        raise ValueError("Unsupported arithmetic expression")
    return walk(node)

class ToolSuite:
    def __init__(self, seed=7):
        self.seed = seed
        self.root = Path(__file__).parent / "q1_corpus"

    def call(self, name, payload, inject=None):
        if inject and inject.get("mode") == "timeout":
            return {"status":"timeout","message":"Tool timed out (simulated)"}
        if inject and inject.get("mode") == "error":
            return {"status":"error","message":"Simulated malformed tool response"}
        if name == "calculator":
            value = safe_eval(payload.get("expression","0"))
            if inject and inject.get("mode") == "wrong":
                value = value + 17  # plausible numeric corruption for verification exercise
            return {"status":"ok","value":value,"expression":payload.get("expression")}
        if name == "q1_lookup":
            q = payload.get("query","").lower()
            stopwords = {"what","when","where","which","does","have","from","with","that","this","current","calculate","percent"}
            q_terms = [w for w in dict.fromkeys(re.findall(r"[a-z0-9]+", q)) if len(w) > 3 and w not in stopwords]
            docs = []
            for p in self.root.glob("*.md"):
                txt = p.read_text(encoding="utf-8")
                norm = txt.lower().replace(",", "")
                score = sum(1 for w in q_terms if w in txt.lower() or w in norm)
                if score: docs.append((score,p.name,txt))
            docs.sort(reverse=True)
            selected = docs[:3]
            excerpts = []
            kept_sources = []
            for score,doc_name,txt in selected:
                raw_lines = [ln.strip() for ln in txt.splitlines()]
                # Score lines by rarity-weighted term matches so specific rows (e.g. "Lead") aren't dropped by headers.
                term_df = {
                    w: sum(1 for ln in raw_lines if w in ln.lower() or w in ln.lower().replace(",", ""))
                    for w in q_terms
                }
                scored_lines = []
                for idx, ln in enumerate(raw_lines):
                    if not ln or re.fullmatch(r"[\|\-\s:]+", ln):
                        continue
                    ln_l = ln.lower()
                    ln_norm = ln_l.replace(",", "")
                    hits = [w for w in q_terms if w in ln_l or w in ln_norm]
                    if hits:
                        line_score = sum(1.0 / term_df[w] for w in hits if term_df[w] > 0)
                        scored_lines.append((line_score, idx))
                if not scored_lines:
                    continue
                scored_lines.sort(key=lambda x: (-x[0], x[1]))
                chosen_idxs = set()
                for _, idx in scored_lines[:4]:
                    chosen_idxs.add(idx)
                    # Include wrapped continuation line when a sentence does not end cleanly.
                    if not raw_lines[idx].endswith((".", "|", ":") ) and idx + 1 < len(raw_lines) and raw_lines[idx + 1]:
                        chosen_idxs.add(idx + 1)
                picked = [raw_lines[i] for i in sorted(chosen_idxs)]
                excerpts.append(f"[{doc_name}] " + " ".join(picked))
                kept_sources.append(doc_name)
            answer = " ".join(excerpts) if excerpts else "No supporting passage found in Q1 corpus; abstain."
            if inject and inject.get("mode") == "wrong":
                answer = "The per diem is INR 99,000 per day. [fabricated tool output]"
            return {"status":"ok","answer":answer,"sources":kept_sources}
        if name == "unit_converter":
            q = payload.get("query","").lower()
            m = re.search(r"(-?\d+(?:\.\d+)?)\s*(km|kilometers?)\s*(?:to|in)\s*(miles?)",q)
            if m:
                return {"status":"ok","answer":f"{m.group(1)} km = {float(m.group(1))*0.621371:.4f} miles"}
            m = re.search(r"(-?\d+(?:\.\d+)?)\s*(c|celsius)\s*(?:to|in)\s*(f|fahrenheit)",q)
            if m:
                v=float(m.group(1)); return {"status":"ok","answer":f"{v} C = {v*9/5+32:.2f} F"}
            return {"status":"ok","answer":"Conversion pattern not recognized; ask for a clearer unit pair."}
        return {"status":"error","message":f"Unknown tool: {name}"}
