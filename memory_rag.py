"""Semantic memory retrieval (RAG) with Ollama embeddings and offline fallback."""
import http.client
import json
import math
import re

DEFAULT_EMBED = "nomic-embed-text"
STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how", "i",
    "in", "is", "it", "me", "my", "of", "on", "or", "should", "that", "the",
    "this", "to", "what", "when", "where", "which", "who", "with", "you", "your",
})


def tokens(text):
    return [t for t in re.findall(r"[a-z0-9]{2,}", text.casefold()) if t not in STOP]


def embed(text, model=DEFAULT_EMBED, timeout=6):
    body = json.dumps({"model": model, "prompt": text[:4000]})
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=timeout)
    try:
        conn.request("POST", "/api/embeddings", body, {"Content-Type": "application/json"})
        resp = conn.getresponse()
        if resp.status != 200:
            raise RuntimeError(f"Ollama embeddings returned {resp.status}.")
        vec = json.loads(resp.read(512000)).get("embedding")
        if not isinstance(vec, list) or not vec or not all(isinstance(x, (int, float)) for x in vec):
            raise ValueError("Invalid embedding vector.")
        return vec
    finally:
        conn.close()


def cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def lexical_score(query_tokens, doc_text):
    if not query_tokens:
        return 0.0
    doc_tokens = set(tokens(doc_text))
    if not doc_tokens:
        return 0.0
    overlap = len(query_tokens & doc_tokens)
    return overlap / math.sqrt(len(query_tokens) * len(doc_tokens))


def index_memory(store, key, text, embed_model=DEFAULT_EMBED, use_ollama=True):
    """Best-effort vector cache encrypted in vault.db."""
    if not use_ollama or not embed_model:
        return False
    try:
        vec = embed(text, embed_model)
    except Exception:
        return False
    existing = next((k for k, v in store.items("memory_vec") if v.get("key") == key), None)
    payload = {"key": key, "model": embed_model, "vec": vec}
    if existing is not None:
        store.update("memory_vec", existing, payload)
    else:
        store.save("memory_vec", payload)
    return True


def remove_memory_vec(store, key):
    for vk, v in list(store.items("memory_vec")):
        if v.get("key") == key:
            store.remove(vk)


def retrieve(store, query, limit=6, max_chars=6000, embed_model=DEFAULT_EMBED, use_ollama=True):
    """Return the most relevant saved memories using cosine RAG or lexical fallback."""
    entries = list(store.items("memory"))
    if not entries:
        return []
    vec_map = {}
    qvec = None
    if use_ollama and embed_model:
        for _, v in store.items("memory_vec"):
            if v.get("model") == embed_model and isinstance(v.get("vec"), list):
                vec_map[v.get("key")] = v["vec"]
        if vec_map:
            try:
                qvec = embed(query, embed_model)
            except Exception:
                qvec = None

    qtok = set(tokens(query))
    scored = []
    for idx, (key, text) in enumerate(entries):
        recency = 1.0 / (1.0 + idx)
        if qvec is not None and key in vec_map:
            score = cosine(qvec, vec_map[key]) + 0.05 * recency
        else:
            score = lexical_score(qtok, text) + 0.15 * recency
        scored.append((score, text))

    scored.sort(key=lambda item: item[0], reverse=True)
    selected = []
    used = 0
    for _, text in scored[:max(1, limit)]:
        if used + len(text) > max_chars and selected:
            break
        selected.append(text[:max(0, max_chars - used)])
        used += len(selected[-1]) + 1
        if used >= max_chars:
            break
    return selected
