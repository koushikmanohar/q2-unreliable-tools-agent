import argparse, csv, json, os
from pathlib import Path
from agent import ReActAgent

QUERIES = [
    ("simple_calc","Calculate 19 plus 23.",None,True),
    ("simple_lookup","What is the current international travel per diem?",None,True),
    ("multi_policy_calc","What is the current home office equipment limit and calculate 15 percent of 40000.",None,True),
    ("multi_convert","Convert 12 km to miles and calculate 12 plus 8.",None,True),
    ("failure_timeout","What is the Lead notice period?",{"tool":"q1_lookup","mode":"timeout"},True),
    ("failure_plausible_wrong","What is the international travel per diem?",{"tool":"q1_lookup","mode":"wrong"},True),
]
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--evaluate",action="store_true")
    ap.add_argument("--no-llm",action="store_true")
    ap.add_argument("--question")
    args=ap.parse_args()
    root=Path(__file__).parent
    agent=ReActAgent(llm_verification=not args.no_llm)
    if args.question:
        t=agent.run(args.question)
        print(t["final_answer"])
        return
    if args.evaluate:
        out=root/"outputs"; traces=root/"traces"
        out.mkdir(parents=True, exist_ok=True)
        traces.mkdir(parents=True, exist_ok=True)
        rows=[]
        for name,q,inject,_ in QUERIES:
            t=agent.run(q,inject=inject)
            (traces/f"{name}.json").write_text(json.dumps(t,indent=2),encoding="utf-8")
            final_v=t.get("final_verification_result") or {}
            rows.append({"query_id":name,"question":q,"steps":len(t["events"]),
                         "tools_called":sum(1 for e in t["events"] if e.get("type")=="action"),
                         "final_answer":t["final_answer"],"verification_fired":any(e.get("type")=="verification" for e in t["events"]),
                         "verification_method":t.get("verification_method") or "",
                         "rejection_reason":t.get("rejection_reason") or "",
                         "correction_attempted":bool(t.get("correction_attempted")),
                         "final_verification_method":final_v.get("method") or "",
                         "final_verification_passed":final_v.get("passed"),
                         "verification_changed_answer":t["verification_changed_answer"],
                         "failure_injected":bool(inject),"failure_mode":inject["mode"] if inject else "",
                         "helped_or_hurt":"helped" if t["verification_changed_answer"] else "no change"})
        with (out/"agent_eval.csv").open("w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=rows[0].keys()); w.writeheader(); w.writerows(rows)
        print("Evaluation complete. See outputs/agent_eval.csv and traces/.")
        print(f"LLM verification enabled: {not args.no_llm}")
        print(f"GEMINI_API_KEY configured: {bool(os.getenv('GEMINI_API_KEY'))}")
        print(f"OPENAI_API_KEY configured: {bool(os.getenv('OPENAI_API_KEY'))}")
        print("Provider order (auto): Gemini (if GEMINI_API_KEY set) -> Ollama -> OpenAI (if OPENAI_API_KEY set) -> deterministic fallback.")
        for r in rows:
            print(
                f"  - {r['query_id']}: method={r['verification_method']}, "
                f"correction_attempted={r['correction_attempted']}, "
                f"changed_answer={r['verification_changed_answer']}, "
                f"final_method={r['final_verification_method']}, "
                f"final_passed={r['final_verification_passed']}"
            )
    else:
        print("Ask a question. Type 'exit' to stop.")
        while True:
            q=input("Question: ").strip()
            if q.lower() in ("exit","quit"): break
            t=agent.run(q)
            print("\n"+t["final_answer"]+"\n")
if __name__=="__main__": main()
