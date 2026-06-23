import os
import time
import re
from typing import List, Dict, Any
from pypdf import PdfReader
from openai import OpenAI

def load_dotenv():
    """
    Manually load .env file from workspace root to avoid external dependencies.
    """
    workspace_root = '/Users/vuanh4569/Coding/VinUniHomeWork/2A202600571-HaVuAnh-Day19'
    dotenv_path = os.path.join(workspace_root, '.env')
    if os.path.exists(dotenv_path):
        with open(dotenv_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#'):
                    key_val = line.split('=', 1)
                    if len(key_val) == 2:
                        k, v = key_val[0].strip(), key_val[1].strip()
                        # Remove surrounding quotes
                        if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
                            v = v[1:-1]
                        os.environ[k] = v

# Load variables
load_dotenv()

# Initialize OpenAI client
api_key = os.environ.get("OPENAI_API_KEY")
client = OpenAI(api_key=api_key) if api_key else None

# Track token usage globally for cost analysis
token_usage = {
    "input_tokens": 0,
    "output_tokens": 0,
    "calls": 0
}

def call_llm(prompt: str, system_prompt: str = "You are a helpful assistant.", model: str = "gpt-4o-mini", temperature: float = 0.0, max_tokens: int = 2000) -> str:
    """
    Calls the OpenAI API with retry logic and tracks token usage.
    """
    global token_usage, client
    
    # Reload env and re-init client if client is not set (in case key was set after import)
    if client is None:
        load_dotenv()
        api_key = os.environ.get("OPENAI_API_KEY")
        if api_key:
            client = OpenAI(api_key=api_key)
            
    if client is None:
        raise ValueError("OPENAI_API_KEY is not set. Please create a '.env' file in the workspace root with 'OPENAI_API_KEY=your_key' or set it in your environment.")

    retries = 3
    delay = 2
    
    for attempt in range(retries):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt}
                ],
                max_tokens=max_tokens,
                temperature=temperature
            )
            # Track usage
            if response.usage:
                token_usage["input_tokens"] += response.usage.prompt_tokens
                token_usage["output_tokens"] += response.usage.completion_tokens
            token_usage["calls"] += 1
            
            return response.choices[0].message.content or ""
        except Exception as e:
            if attempt == retries - 1:
                print(f"Error calling LLM (OpenAI) after {retries} attempts: {e}")
                raise e
            print(f"LLM call failed (attempt {attempt + 1}/{retries}): {e}. Retrying in {delay}s...")
            time.sleep(delay)
            delay *= 2
    return ""

def get_embeddings(texts: List[str], model: str = "text-embedding-3-small") -> List[List[float]]:
    """
    Computes embeddings for a list of texts using the OpenAI API.
    """
    global client
    if not texts:
        return []
    if client is None:
        load_dotenv()
        api_key = os.environ.get("OPENAI_API_KEY")
        if api_key:
            client = OpenAI(api_key=api_key)
    if client is None:
        raise ValueError("OPENAI_API_KEY is not set.")
    
    retries = 3
    delay = 2
    for attempt in range(retries):
        try:
            response = client.embeddings.create(
                input=texts,
                model=model
            )
            return [item.embedding for item in response.data]
        except Exception as e:
            if attempt == retries - 1:
                print(f"Error getting embeddings: {e}")
                raise e
            print(f"Embeddings call failed (attempt {attempt + 1}/{retries}): {e}. Retrying in {delay}s...")
            time.sleep(delay)
            delay *= 2
    return []

def get_embedding(text: str, model: str = "text-embedding-3-small") -> List[float]:
    """
    Computes embedding for a single text using the OpenAI API.
    """
    embeddings = get_embeddings([text], model=model)
    return embeddings[0] if embeddings else []

def read_document(file_path: str) -> str:
    """
    Reads a file from the dataset, checking if it is a PDF or a text file.
    """
    try:
        with open(file_path, 'rb') as f:
            header = f.read(4)
            is_pdf = (header == b'%PDF')
    except Exception as e:
        print(f"Error checking file type of {file_path}: {e}")
        return ""
        
    if is_pdf:
        try:
            reader = PdfReader(file_path)
            text_parts = []
            for page in reader.pages:
                page_text = page.extract_text()
                if page_text:
                    text_parts.append(page_text)
            return "\n\n--- Page Break ---\n\n".join(text_parts)
        except Exception as e:
            print(f"Error reading PDF file {file_path}: {e}")
            return ""
    else:
        try:
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                return f.read()
        except Exception as e:
            print(f"Error reading text file {file_path}: {e}")
            return ""

def chunk_text(text: str, chunk_size: int = 1500, overlap: int = 200) -> List[str]:
    """
    Splits text into overlapping chunks.
    """
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunk = text[start:end]
        chunks.append(chunk)
        if end == len(text):
            break
        start += (chunk_size - overlap)
    return chunks

def clean_entity_name(name: str) -> str:
    """
    Cleans entity name for normalisation.
    """
    if not name:
        return ""
    name = name.strip()
    name = re.sub(r'\s+', ' ', name)
    name = name.strip('\'".,()[]{}')
    return name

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
