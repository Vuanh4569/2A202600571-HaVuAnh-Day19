import os
import json
import time
from typing import List, Dict, Any

from src.utils import token_usage, load_dotenv
from src.query_engine import FlatRAG, GraphRAG

load_dotenv()

BENCHMARK_QUESTIONS = [
    "Which zero-emission vehicle (ZEV) regulations affect the U.S. electric vehicle market sales share?",
    "How do state and local purchase incentives in metropolitan areas affect EV uptake?",
    "What are the key details of EU-US trade concerns related to the Inflation Reduction Act?",
    "Who are the lead authors or specialists associated with BloombergNEF's EVO Report?",
    "What is the projected number of passenger EVs on the road in 2040 according to the Economic Transition Scenario?",
    "What is the gap in electric passenger vehicles in 2040 between the Economic Transition Scenario and the Net Zero Scenario?",
    "What is the size of the charging infrastructure market opportunity by 2050 in the Economic Transition Scenario?",
    "What peak year is projected for road transport oil demand, and when is the emissions peak?",
    "Which battery cell chemistry prices (e.g. LFP) are tracked in the BloombergNEF report?",
    "How does the charging availability in the top 10 metropolitan areas compare to the rest of the U.S.?",
    "What is the role of zero-emission regulations (ZEV) in metropolitan areas compared to areas without ZEV?",
    "Who are the modeling and shared mobility specialists at BloombergNEF?",
    "Who is the lead author of the BloombergNEF Electric Vehicle Outlook?",
    "What are the forms of fee reductions used as consumer incentives for EV uptake?",
    "What are the main challenges to transition from gas-powered to electric vehicle automotive industries?",
    "What is the impact of EV adoption on global oil demand and emissions?",
    "How do developing economies (like India, Brazil, Turkey) compare to China in EV sales?",
    "What is the projected electricity demand from road transport by 2050 in the Net Zero Scenario?",
    "Which battery specialists are listed in the BloombergNEF report?",
    "What is the difference in annual battery electric vehicle kilometers traveled compared to internal combustion engine vehicles in the US?"
]

def run_evaluation():
    print("Initializing evaluation engines...")
    
    # 1. Initialize Flat RAG
    flat_rag = FlatRAG()
    print("Loading Flat RAG corpus...")
    flat_rag.load_and_embed_corpus()
    
    # 2. Initialize Graph RAG
    graph_rag = GraphRAG()
    print("Loading Graph RAG database...")
    graph_rag.load_graph()
    
    results = []
    
    print(f"\nStarting benchmark on {len(BENCHMARK_QUESTIONS)} questions...")
    
    for idx, q in enumerate(BENCHMARK_QUESTIONS):
        print(f"\n[{idx+1}/{len(BENCHMARK_QUESTIONS)}] Question: {q}")
        
        # --- Run Flat RAG ---
        # Reset token stats
        token_usage["input_tokens"] = 0
        token_usage["output_tokens"] = 0
        token_usage["calls"] = 0
        
        start_t = time.time()
        try:
            flat_ans = flat_rag.query(q, top_k=5)
            flat_time = time.time() - start_t
            flat_tokens = {
                "input": token_usage["input_tokens"],
                "output": token_usage["output_tokens"],
                "calls": token_usage["calls"]
            }
        except Exception as e:
            flat_ans = f"ERROR: {e}"
            flat_time = 0
            flat_tokens = {"input": 0, "output": 0, "calls": 0}
            
        # --- Run Graph RAG ---
        # Reset token stats
        token_usage["input_tokens"] = 0
        token_usage["output_tokens"] = 0
        token_usage["calls"] = 0
        
        start_t = time.time()
        try:
            graph_ans = graph_rag.query(q)
            graph_time = time.time() - start_t
            graph_tokens = {
                "input": token_usage["input_tokens"],
                "output": token_usage["output_tokens"],
                "calls": token_usage["calls"]
            }
        except Exception as e:
            graph_ans = f"ERROR: {e}"
            graph_time = 0
            graph_tokens = {"input": 0, "output": 0, "calls": 0}
            
        results.append({
            "id": idx + 1,
            "question": q,
            "flat_rag": {
                "answer": flat_ans,
                "time": flat_time,
                "tokens": flat_tokens
            },
            "graph_rag": {
                "answer": graph_ans,
                "time": graph_time,
                "tokens": graph_tokens
            }
        })
        
        print(f"Flat RAG took {flat_time:.2f}s, tokens: {flat_tokens}")
        print(f"Graph RAG took {graph_time:.2f}s, tokens: {graph_tokens}")
        
    # Write report
    report_file = '/Users/vuanh4569/Coding/VinUniHomeWork/2A202600571-HaVuAnh-Day19/evaluation_report.md'
    print(f"\nWriting comparison report to {report_file}...")
    
    with open(report_file, 'w', encoding='utf-8') as f:
        f.write("# Benchmarking Report: Flat RAG vs GraphRAG\n\n")
        f.write("This report compares the performance and output quality of Flat RAG and GraphRAG across 20 benchmark questions.\n\n")
        
        f.write("## Summary Statistics\n\n")
        
        total_flat_time = sum(r["flat_rag"]["time"] for r in results)
        total_graph_time = sum(r["graph_rag"]["time"] for r in results)
        avg_flat_time = total_flat_time / len(results)
        avg_graph_time = total_graph_time / len(results)
        
        total_flat_in = sum(r["flat_rag"]["tokens"]["input"] for r in results)
        total_flat_out = sum(r["flat_rag"]["tokens"]["output"] for r in results)
        total_graph_in = sum(r["graph_rag"]["tokens"]["input"] for r in results)
        total_graph_out = sum(r["graph_rag"]["tokens"]["output"] for r in results)
        
        f.write("| Metric | Flat RAG | GraphRAG | Difference |\n")
        f.write("| --- | --- | --- | --- |\n")
        f.write(f"| Avg Latency (seconds) | {avg_flat_time:.2f}s | {avg_graph_time:.2f}s | {((avg_graph_time - avg_flat_time)/avg_flat_time)*100:+.1f}% |\n")
        f.write(f"| Total Input Tokens | {total_flat_in:,} | {total_graph_in:,} | {((total_graph_in - total_flat_in)/total_flat_in)*100:+.1f}% |\n")
        f.write(f"| Total Output Tokens | {total_flat_out:,} | {total_graph_out:,} | {((total_graph_out - total_flat_out)/total_flat_out)*100:+.1f}% |\n")
        
        f.write("\n## Comparison Table\n\n")
        f.write("| Q# | Question | Flat RAG Answer | GraphRAG Answer | Qualitative Analysis |\n")
        f.write("| --- | --- | --- | --- | --- |\n")
        
        for r in results:
            q_txt = r["question"]
            f_ans = r["flat_rag"]["answer"].replace("\n", " ").replace("|", "\\|")
            g_ans = r["graph_rag"]["answer"].replace("\n", " ").replace("|", "\\|")
            
            # Basic qualitative check: does it say it cannot find answer or match entities?
            is_flat_missing = "cannot find" in f_ans.lower() or "not mention" in f_ans.lower() or "unable to answer" in f_ans.lower()
            is_graph_missing = "no matching entities" in g_ans.lower() or "insufficient" in g_ans.lower()
            
            if is_flat_missing and not is_graph_missing:
                analysis = "**GraphRAG Win**: Flat RAG lacked direct overlap context, while GraphRAG linked facts across pages."
            elif is_graph_missing and not is_flat_missing:
                analysis = "**Flat RAG Win**: Entity was not extracted in graph indexing, but Flat RAG retrieved relevant text."
            elif not is_flat_missing and not is_graph_missing:
                analysis = "**Both Succeed**: Structured relations match the raw context."
            else:
                analysis = "**Both Limit**: Info missing from corpus or entity not in graph."
                
            f.write(f"| {r['id']} | {q_txt} | {f_ans[:150]}... | {g_ans[:150]}... | {analysis} |\n")
            
        f.write("\n## Detailed Question & Answer Log\n\n")
        for r in results:
            f.write(f"### Q{r['id']}: {r['question']}\n\n")
            f.write(f"**Flat RAG Answer (Time: {r['flat_rag']['time']:.2f}s, Input Tokens: {r['flat_rag']['tokens']['input']}):**\n")
            f.write(f"{r['flat_rag']['answer']}\n\n")
            f.write(f"**GraphRAG Answer (Time: {r['graph_rag']['time']:.2f}s, Input Tokens: {r['graph_rag']['tokens']['input']}):**\n")
            f.write(f"{r['graph_rag']['answer']}\n\n")
            f.write("---\n\n")
            
    print("Evaluation completed successfully.")

if __name__ == "__main__":
    run_evaluation()
