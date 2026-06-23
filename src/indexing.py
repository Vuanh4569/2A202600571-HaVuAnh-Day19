import os
import re
import json
import hashlib
import time
import threading
from typing import List, Tuple, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
import networkx as nx
import matplotlib.pyplot as plt

from src.utils import read_document, chunk_text, call_llm, clean_entity_name, load_dotenv

load_dotenv()

CACHE_FILE = '/Users/vuanh4569/Coding/VinUniHomeWork/2A202600571-HaVuAnh-Day19/src/cache_triples_12k.json'
GRAPH_FILE = '/Users/vuanh4569/Coding/VinUniHomeWork/2A202600571-HaVuAnh-Day19/src/knowledge_graph.gml'
VISUALIZATION_FILE = '/Users/vuanh4569/Coding/VinUniHomeWork/2A202600571-HaVuAnh-Day19/knowledge_graph.png'
DATASET_DIR = '/Users/vuanh4569/Coding/VinUniHomeWork/2A202600571-HaVuAnh-Day19/dataset'

EXTRACTION_SYSTEM_PROMPT = """You are a precise knowledge graph extraction engine.
Your task is to analyze the provided text chunk and extract entity-relation-entity triples.

Identify key entities (like Organizations, People, Products, Technologies, Locations, Policies, Events) and the relationships between them.
For each extracted relation, output in the format:
Subject | Relation | Object | SubjectType | ObjectType

Guidelines:
- Keep the Relation short, uppercase, and underscore-separated (e.g., FOUNDED_BY, PARTNERED_WITH, COMPETES_WITH, ACQUIRED, DEVELOPED, LOCATED_IN, CRITICIZED, INVESTED_IN, LAUNCHED, INFLUENCED_BY, COMPLIED_WITH, EXCEEDED).
- Make sure both Subject and Object are specific entities mentioned in the text.
- Do not extract vague concepts.
- Do not include introductory text, headers, or explanations. Only output the pipe-separated triples, one per line. If no triples are found, output nothing.
"""

# Regexp to match relevant chunks for Tech Company & EV Corpus
KEYWORD_PATTERN = re.compile(
    r'tesla|openai|google|microsoft|apple|nvidia|intel|tsmc|byd|volkswagen|ford|gm|meta|amazon|'
    r'toyota|honda|samsung|hyundai|rivian|lucid|waymo|cruise|chatgpt|claude|gemini|semiconductor|'
    r'battery|autonomous|electric vehicle|evs|charging|inflation reduction act|ira', 
    re.IGNORECASE
)

# Thread Lock for safe cache writing
cache_lock = threading.Lock()
cache = {}

def normalize_entity(name: str) -> str:
    """
    Cleans and normalizes entity names, stripping common business suffixes
    and merging known synonyms for the Tech Company Corpus.
    """
    if not name:
        return ""
    
    # Strip spaces and convert multiple spaces to single
    name = name.strip()
    name = re.sub(r'\s+', ' ', name)
    name = name.strip('\'".,()[]{}')
    
    # Standardize casing to Title Case, preserving acronyms
    words = name.split()
    normalized_words = []
    for w in words:
        w_clean = w.strip('\'".,()[]{}')
        if w_clean.isupper() and len(w_clean) <= 5:
            normalized_words.append(w_clean)
        else:
            normalized_words.append(w.capitalize())
    name = " ".join(normalized_words)
    
    # Lowercase for comparison
    name_lower = name.lower()
    
    # Strip common business suffixes
    suffixes = [" inc", " llc", " corp", " corporation", " ltd", " co", " lp", " l.p.", " group"]
    for s in suffixes:
        if name_lower.endswith(s):
            name = name[:-len(s)].strip()
            name_lower = name.lower()
        elif name_lower.endswith(s + "."):
            name = name[:-len(s)-1].strip()
            name_lower = name.lower()
            
    # Standardize major entities
    if name_lower in ["google", "google inc", "google llc", "alphabet", "alphabet inc"]:
        return "Google"
    if name_lower in ["tesla", "tesla inc", "tesla motors", "tesla motors inc"]:
        return "Tesla"
    if name_lower in ["openai", "openai inc", "openai llc", "openai lp"]:
        return "OpenAI"
    if name_lower in ["microsoft", "microsoft corp", "microsoft corporation"]:
        return "Microsoft"
    if name_lower in ["apple", "apple inc", "apple computer"]:
        return "Apple"
    if name_lower in ["united states", "u.s.", "us", "usa", "u.s.a.", "us government", "u.s. government"]:
        return "United States"
    if name_lower in ["china", "peoples republic of china", "prc"]:
        return "China"
    if name_lower in ["european union", "eu"]:
        return "European Union"
    if name_lower in ["electric vehicle", "ev", "evs", "electric vehicles"]:
        return "Electric Vehicle"
    if name_lower in ["bloombergnef", "bnef", "bloomberg"]:
        return "Bloomberg"
    if name_lower in ["volkswagen", "vw", "volkswagen group"]:
        return "Volkswagen"
    if name_lower in ["general motors", "gm"]:
        return "General Motors"
    if name_lower in ["byd", "byd auto"]:
        return "BYD"
        
    return name

def load_cache() -> Dict[str, List[List[str]]]:
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading cache: {e}")
    return {}

def save_cache(cache_data: Dict[str, List[List[str]]]):
    try:
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
        with open(CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(cache_data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Error saving cache: {e}")

def parse_triples_output(output_text: str) -> List[Tuple[str, str, str, str, str]]:
    triples = []
    lines = output_text.strip().split('\n')
    for line in lines:
        line = line.strip()
        if not line or '|' not in line:
            continue
        parts = [p.strip() for p in line.split('|')]
        if len(parts) >= 3:
            subj = clean_entity_name(parts[0])
            rel = parts[1].strip().upper().replace(' ', '_')
            obj = clean_entity_name(parts[2])
            subj_type = parts[3].strip().title() if len(parts) > 3 else "Entity"
            obj_type = parts[4].strip().title() if len(parts) > 4 else "Entity"
            
            # Normalize relation
            rel = re.sub(r'[^A-Z_]', '', rel)
            
            if subj and rel and obj:
                triples.append((subj, rel, obj, subj_type, obj_type))
    return triples

def process_single_chunk(chunk_data: Tuple[str, str, str, int]) -> Tuple[List[Tuple[str, str, str, str, str]], str]:
    """
    Worker function to call LLM for a single chunk, with thread-safe caching.
    """
    global cache
    chunk, chunk_hash, doc_file, chunk_idx = chunk_data
    try:
        prompt = f"Text to extract triples from:\n\n{chunk}"
        llm_response = call_llm(prompt, system_prompt=EXTRACTION_SYSTEM_PROMPT, model="gpt-4o-mini", max_tokens=2000)
        triples = parse_triples_output(llm_response)
        
        with cache_lock:
            cache[chunk_hash] = [[t[0], t[1], t[2], t[3], t[4]] for t in triples]
            save_cache(cache)
            
        print(f"Extracted {len(triples)} triples from {doc_file} chunk {chunk_idx}.")
        return triples, doc_file
    except Exception as e:
        print(f"Failed to extract from {doc_file} chunk {chunk_idx}: {e}")
        return [], doc_file

def build_and_index():
    global cache
    print("Starting concurrent indexing and graph construction...")
    start_time = time.time()
    
    # Load cache
    cache = load_cache()
    
    # Find all documents
    doc_files = [f for f in os.listdir(DATASET_DIR) if f.startswith("doc_") and f.endswith(".txt")]
    doc_files.sort(key=lambda x: int(re.search(r'\d+', x).group()))
    
    all_chunks = []
    
    print(f"Found {len(doc_files)} documents to index.")
    
    # Read and chunk all documents (using larger chunks for efficiency)
    for doc_file in doc_files:
        path = os.path.join(DATASET_DIR, doc_file)
        text = read_document(path)
        if not text:
            continue
            
        chunks = chunk_text(text, chunk_size=12000, overlap=1500)
        for i, chunk in enumerate(chunks):
            # Check if this chunk is relevant
            if KEYWORD_PATTERN.search(chunk):
                chunk_hash = hashlib.md5(chunk.encode('utf-8')).hexdigest()
                all_chunks.append((chunk, chunk_hash, doc_file, i))
            
    print(f"Total relevant chunks generated: {len(all_chunks)}")
    
    # Separate into cached and uncached
    extracted_triples = []
    uncached_items = []
    cache_hits = 0
    new_calls = 0
    
    for item in all_chunks:
        chunk, chunk_hash, doc_file, chunk_idx = item
        if chunk_hash in cache:
            cached_triples = cache[chunk_hash]
            for t in cached_triples:
                if len(t) == 5:
                    extracted_triples.append((t[0], t[1], t[2], t[3], t[4], doc_file))
            cache_hits += 1
        else:
            uncached_items.append(item)
            
    print(f"Pre-scan: {cache_hits} chunks loaded from cache. {len(uncached_items)} chunks need API extraction.")
    
    # Process uncached chunks concurrently using ThreadPoolExecutor
    if uncached_items:
        print(f"Spawning 15 concurrent threads for API calls...")
        with ThreadPoolExecutor(max_workers=15) as executor:
            futures = {executor.submit(process_single_chunk, item): item for item in uncached_items}
            for fut in as_completed(futures):
                triples, doc_file = fut.result()
                for t in triples:
                    extracted_triples.append((t[0], t[1], t[2], t[3], t[4], doc_file))
                new_calls += 1
                
    print(f"Extraction complete. Cache hits: {cache_hits}, New API calls: {new_calls}")
    
    # Build Graph with normalization
    G = nx.MultiDiGraph()
    
    for subj, rel, obj, subj_type, obj_type, doc_file in extracted_triples:
        norm_subj = normalize_entity(subj)
        norm_obj = normalize_entity(obj)
        
        if not norm_subj or not norm_obj:
            continue
            
        # Add nodes with types
        G.add_node(norm_subj, type=subj_type)
        G.add_node(norm_obj, type=obj_type)
        
        # Add edge with attributes
        G.add_edge(norm_subj, norm_obj, relation=rel, source=doc_file)
        
    print(f"Graph constructed with {G.number_of_nodes()} nodes and {G.number_of_edges()} edges.")
    
    # Save graph in GML format
    nx.write_gml(G, GRAPH_FILE)
    print(f"Graph written to {GRAPH_FILE}")
    
    # Create an image visualization of the top 35 nodes by degree
    degrees = dict(G.degree())
    sorted_nodes = sorted(degrees.items(), key=lambda x: x[1], reverse=True)
    top_nodes = [node for node, deg in sorted_nodes[:35]]
    
    subgraph = G.subgraph(top_nodes)
    
    # Convert MultiDiGraph to DiGraph for drawing
    draw_G = nx.DiGraph()
    for u, v, data in subgraph.edges(data=True):
        relation = data.get('relation', '')
        if draw_G.has_edge(u, v):
            existing = draw_G[u][v]['relation']
            if relation not in existing.split(', '):
                draw_G[u][v]['relation'] = f"{existing}, {relation}"
        else:
            draw_G.add_edge(u, v, relation=relation)
            
    for node in draw_G.nodes():
        draw_G.nodes[node]['type'] = G.nodes[node].get('type', 'Entity')
        
    plt.figure(figsize=(16, 12))
    
    color_map = []
    types_legend = {}
    
    type_colors = {
        'Organization': '#1f77b4',  # blue
        'Person': '#2ca02c',        # green
        'Location': '#d62728',      # red
        'Technology': '#ff7f0e',    # orange
        'Product': '#9467bd',       # purple
        'Policy': '#8c564b',        # brown
        'Date': '#bcbd22',          # yellow-green
        'Event': '#17becf',         # cyan
    }
    
    for node in draw_G.nodes():
        ntype = draw_G.nodes[node].get('type', 'Entity')
        color = type_colors.get(ntype, '#7f7f7f')
        color_map.append(color)
        types_legend[ntype] = color
        
    pos = nx.spring_layout(draw_G, k=0.5, iterations=50, seed=42)
    
    nx.draw_networkx_nodes(draw_G, pos, node_size=1800, node_color=color_map, alpha=0.9)
    nx.draw_networkx_labels(draw_G, pos, font_size=9, font_weight='bold')
    nx.draw_networkx_edges(draw_G, pos, width=1.5, edge_color='#cccccc', arrows=True, arrowsize=15)
    
    edge_labels = {}
    for u, v, data in draw_G.edges(data=True):
        rel = data.get('relation', '')
        if len(rel) > 20:
            rel = rel[:17] + "..."
        edge_labels[(u, v)] = rel
        
    nx.draw_networkx_edge_labels(draw_G, pos, edge_labels=edge_labels, font_size=7, font_color='#666666')
    
    handles = [plt.Line2D([0], [0], marker='o', color='w', markerfacecolor=color, markersize=10, label=label) 
               for label, color in types_legend.items()]
    plt.legend(handles=handles, title="Node Types", loc="upper left")
    
    plt.title("Knowledge Graph - Tech Company Corpus (Top 35 Nodes by Degree)", fontsize=16, fontweight='bold')
    plt.axis('off')
    plt.tight_layout()
    plt.savefig(VISUALIZATION_FILE, dpi=300)
    plt.close()
    
    print(f"Visualization saved to {VISUALIZATION_FILE}")
    
    end_time = time.time()
    elapsed = end_time - start_time
    print(f"Indexing completed in {elapsed:.2f} seconds.")
    
    # Print cost and usage details
    from src.utils import token_usage
    print("\n--- Cost & Token Usage Analysis ---")
    print(f"Total API Calls: {token_usage['calls']}")
    print(f"Total Input Tokens: {token_usage['input_tokens']}")
    print(f"Total Output Tokens: {token_usage['output_tokens']}")
    cost = (token_usage['input_tokens'] * 0.15 + token_usage['output_tokens'] * 0.60) / 1_000_000
    print(f"Estimated Cost: ${cost:.6f}")
    print(f"Elapsed Time: {elapsed:.2f} seconds")
    
    stats = {
        "calls": token_usage['calls'],
        "input_tokens": token_usage['input_tokens'],
        "output_tokens": token_usage['output_tokens'],
        "cost_usd": cost,
        "elapsed_seconds": elapsed,
        "num_nodes": G.number_of_nodes(),
        "num_edges": G.number_of_edges()
    }
    with open('/Users/vuanh4569/Coding/VinUniHomeWork/2A202600571-HaVuAnh-Day19/src/stats.json', 'w') as sf:
        json.dump(stats, sf, indent=2)

if __name__ == "__main__":
    build_and_index()
