import os
import json
import time
import numpy as np
import networkx as nx

from src.utils import read_document, chunk_text, get_embeddings, get_embedding, call_llm, normalize_entity, load_dotenv

load_dotenv()

DATASET_DIR = '/Users/vuanh4569/Coding/VinUniHomeWork/2A202600571-HaVuAnh-Day19/dataset'
GRAPH_FILE = '/Users/vuanh4569/Coding/VinUniHomeWork/2A202600571-HaVuAnh-Day19/src/knowledge_graph.gml'
EMBEDDINGS_FILE = '/Users/vuanh4569/Coding/VinUniHomeWork/2A202600571-HaVuAnh-Day19/src/flat_embeddings.json'

ENTITY_EXTRACTION_SYSTEM_PROMPT = """You are a helpful assistant. Your task is to extract all specific named entities (e.g. companies, people, specific organizations, technologies, locations, policies) from the user's query.
Output the entities as a comma-separated list. Do not include any other text, explanation, or code blocks.
Example query: "What did Elon Musk say about Tesla's partnership with Toyota in 2021?"
Example output: Elon Musk, Tesla, Toyota, 2021
If no entities are found, output nothing.
"""

class FlatRAG:
    def __init__(self):
        self.chunks = []
        self.embeddings = []
        
    def load_and_embed_corpus(self, force_refresh=False):
        """
        Loads the entire dataset, chunks it, and computes embeddings with local JSON caching.
        """
        if not force_refresh and os.path.exists(EMBEDDINGS_FILE):
            print("Loading Flat RAG corpus embeddings from cache...")
            try:
                with open(EMBEDDINGS_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                self.chunks = [item['text'] for item in data]
                self.embeddings = np.array([item['embedding'] for item in data])
                print(f"Loaded {len(self.chunks)} chunks from cache.")
                return
            except Exception as e:
                print(f"Error loading cached embeddings: {e}, re-computing...")
                
        print("Indexing and computing embeddings for Flat RAG...")
        # Find all documents
        doc_files = [f for f in os.listdir(DATASET_DIR) if f.startswith("doc_") and f.endswith(".txt")]
        doc_files.sort()
        
        all_chunks = []
        for doc_file in doc_files:
            path = os.path.join(DATASET_DIR, doc_file)
            text = read_document(path)
            if not text:
                continue
            # Flat RAG typically uses smaller chunk size for better granularity
            chunks = chunk_text(text, chunk_size=1500, overlap=200)
            all_chunks.extend(chunks)
            
        print(f"Total Flat RAG chunks to embed: {len(all_chunks)}")
        
        # Batch embed chunks (OpenAI supports batching)
        embeddings_list = []
        batch_size = 50
        for i in range(0, len(all_chunks), batch_size):
            batch = all_chunks[i:i+batch_size]
            print(f"Embedding batch {i//batch_size + 1}/{(len(all_chunks)-1)//batch_size + 1}...")
            batch_embeddings = get_embeddings(batch)
            embeddings_list.extend(batch_embeddings)
            
        self.chunks = all_chunks
        self.embeddings = np.array(embeddings_list)
        
        # Save cache
        cache_data = [
            {"text": txt, "embedding": list(emb)}
            for txt, emb in zip(self.chunks, self.embeddings)
        ]
        
        try:
            with open(EMBEDDINGS_FILE, 'w', encoding='utf-8') as f:
                json.dump(cache_data, f, ensure_ascii=False, indent=2)
            print(f"Saved Flat RAG embeddings cache to {EMBEDDINGS_FILE}")
        except Exception as e:
            print(f"Error saving Flat RAG embeddings: {e}")

    def query(self, query_text: str, top_k: int = 5) -> str:
        """
        Retrieves top-k similar chunks and generates an answer using OpenAI.
        """
        if len(self.chunks) == 0:
            self.load_and_embed_corpus()
            
        # Get query embedding
        q_emb = np.array(get_embedding(query_text))
        
        # Cosine similarity is dot product if vectors are normalized (OpenAI defaults to normalized)
        similarities = np.dot(self.embeddings, q_emb)
        
        # Sort and get top_k
        top_indices = np.argsort(similarities)[::-1][:top_k]
        
        retrieved_contexts = [self.chunks[idx] for idx in top_indices]
        context = "\n\n---\n\n".join(retrieved_contexts)
        
        # Generate answer
        system_prompt = "You are a helpful assistant. Answer the user's question accurately using ONLY the provided context. If the context does not contain the answer, state that you cannot find the answer in the context (do not hallucinate)."
        prompt = f"Context:\n{context}\n\nQuestion: {query_text}\nAnswer:"
        
        response = call_llm(prompt, system_prompt=system_prompt, model="gpt-4o-mini", temperature=0.0)
        return response

class GraphRAG:
    def __init__(self):
        self.G = None
        
    def load_graph(self):
        """
        Loads GML knowledge graph.
        """
        if os.path.exists(GRAPH_FILE):
            print("Loading knowledge graph GML file...")
            self.G = nx.read_gml(GRAPH_FILE)
            print(f"Loaded graph with {self.G.number_of_nodes()} nodes and {self.G.number_of_edges()} edges.")
        else:
            raise FileNotFoundError(f"Knowledge graph not found at {GRAPH_FILE}. Please run indexing first.")
            
    def extract_entities_from_query(self, query_text: str) -> List[str]:
        """
        Extracts core entities from user query.
        """
        response = call_llm(query_text, system_prompt=ENTITY_EXTRACTION_SYSTEM_PROMPT, model="gpt-4o-mini")
        if not response.strip():
            return []
        entities = [normalize_entity(ent.strip()) for ent in response.split(",") if ent.strip()]
        return [ent for ent in entities if ent]
        
    def query(self, query_text: str) -> str:
        """
        Performs entity extraction, 2-hop BFS traversal, textualization, and answer synthesis.
        """
        if self.G is None:
            self.load_graph()
            
        # Extract entities
        entities = self.extract_entities_from_query(query_text)
        print(f"Query entities extracted: {entities}")
        
        # Match entities with nodes in the graph
        matched_nodes = []
        for ent in entities:
            ent_lower = ent.lower()
            for node in self.G.nodes():
                node_lower = node.lower()
                # Substring matching
                if ent_lower in node_lower or node_lower in ent_lower:
                    if node not in matched_nodes:
                        matched_nodes.append(node)
                        
        print(f"Matched graph nodes: {matched_nodes}")
        
        if not matched_nodes:
            # Fallback: if no nodes matched, tell user we can't find entities in graph
            return "No matching entities found in the knowledge graph to answer this question."
            
        # Traverse graph - BFS 2-hop neighborhood
        visited_nodes = set(matched_nodes)
        retrieved_edges = []
        
        # 1-hop
        hop1_nodes = set()
        for node in matched_nodes:
            if node in self.G:
                # Outgoing edges
                for neighbor in self.G.successors(node):
                    hop1_nodes.add(neighbor)
                    # For MultiDiGraph, iterate through edge keys
                    edge_dict = self.G[node][neighbor]
                    for key in edge_dict:
                        rel = edge_dict[key].get('relation', 'RELATED_TO')
                        retrieved_edges.append((node, rel, neighbor))
                # Incoming edges
                for neighbor in self.G.predecessors(node):
                    hop1_nodes.add(neighbor)
                    edge_dict = self.G[neighbor][node]
                    for key in edge_dict:
                        rel = edge_dict[key].get('relation', 'RELATED_TO')
                        retrieved_edges.append((neighbor, rel, node))
                        
        # 2-hop
        visited_nodes.update(hop1_nodes)
        for node in hop1_nodes:
            if node in self.G:
                for neighbor in self.G.successors(node):
                    if neighbor not in visited_nodes:
                        edge_dict = self.G[node][neighbor]
                        for key in edge_dict:
                            rel = edge_dict[key].get('relation', 'RELATED_TO')
                            retrieved_edges.append((node, rel, neighbor))
                for neighbor in self.G.predecessors(node):
                    if neighbor not in visited_nodes:
                        edge_dict = self.G[neighbor][node]
                        for key in edge_dict:
                            rel = edge_dict[key].get('relation', 'RELATED_TO')
                            retrieved_edges.append((neighbor, rel, node))
                            
        # De-duplicate edges
        unique_edges = list(set(retrieved_edges))
        
        # Textualization: format facts into sentences/bullet points
        facts = []
        for subj, rel, obj in unique_edges:
            # Clean relation display
            rel_display = rel.lower().replace('_', ' ')
            facts.append(f"- {subj} {rel_display} {obj}")
            
        context = "\n".join(facts)
        print(f"Retrieved {len(facts)} facts from the graph.")
        
        # Synthesize answer
        system_prompt = (
            "You are a helpful assistant. Answer the user's question using ONLY the provided structured facts from a knowledge graph. "
            "Integrate the facts naturally into a coherent, flowing paragraph. Do not hallucinate or add external knowledge. "
            "If the facts are insufficient to answer, explain why."
        )
        prompt = f"Knowledge Graph Facts:\n{context}\n\nQuestion: {query_text}\nAnswer:"
        
        response = call_llm(prompt, system_prompt=system_prompt, model="gpt-4o-mini", temperature=0.0)
        return response

if __name__ == "__main__":
    # Test query engines
    print("Testing Query Engines...")
    
    # 1. Flat RAG
    print("\n--- Test Flat RAG ---")
    flat = FlatRAG()
    flat.load_and_embed_corpus()
    res_flat = flat.query("Who founded OpenAI?")
    print(f"Flat RAG Answer: {res_flat}")
    
    # 2. Graph RAG
    print("\n--- Test Graph RAG ---")
    grag = GraphRAG()
    grag.load_graph()
    res_grag = grag.query("Who founded OpenAI?")
    print(f"Graph RAG Answer: {res_grag}")
