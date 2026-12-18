import json
import hashlib
import re
from pathlib import Path
from functools import lru_cache
from fastembed import TextEmbedding
from psycopg.rows import dict_row

from nimbus_service.database import get_connection


MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "knowledge.jsonl"
CHUNK_SIZE = 55
OVERLAP = 10

@lru_cache
def get_model():
    '''получаем модель для векторизации'''
    return TextEmbedding(MODEL_NAME, threads=2)

def chunk_text(text):
    '''делим текст на чанки'''
    words = text.split()
    for start in range(0, len(words), CHUNK_SIZE - OVERLAP):
        yield " ".join(words[start:start + CHUNK_SIZE])
        if start + CHUNK_SIZE >= len(words):
            break

def get_index_id(path=DATA_PATH):
    config = f"{MODEL_NAME}:{CHUNK_SIZE}:{OVERLAP}"
    return hashlib.sha256(path.read_bytes() + config.encode()).hexdigest()

def index_documents(path=DATA_PATH):
    """создание векторной бд"""
    index_id = get_index_id(path)
    docs = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    chunks = []

    for doc in docs:
        for chunk_id, text in enumerate(chunk_text(doc["text"])):
            chunks.append({**doc, "index_id": index_id, "chunk_id": chunk_id, "text": text})

    # векторизуем тексты
    vectors = get_model().embed([f'{c["title"]}. {c["text"]}' for c in chunks])
    for chunk, vector in zip(chunks, vectors):
        chunk["embedding"] = str(vector.tolist())

    # сохр полученный вектор-текст в бд
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.executemany("""
                INSERT INTO rag.chunks (
                    index_id, document_id, version, chunk_id,
                    title, text, scope, tenant_id, status,
                    source_kind, embedding
                )
                VALUES (
                    %(index_id)s, %(document_id)s, %(version)s,
                    %(chunk_id)s, %(title)s, %(text)s,
                    %(scope)s, %(tenant_id)s, %(status)s,
                    %(source_kind)s, %(embedding)s::vector
                )
                ON CONFLICT DO NOTHING
            """, chunks)

    return index_id

def search_knowledge(query, identity, k=6, index_id=None):
    """поиск по векторной бд"""
    index_id = index_id or get_index_id()
    terms = re.findall(r"\b(?:note-\d+|saml|sso|linux|429|retry-after|p[123])\b", query.lower())
    for stem in ("корзин", "версий", "эскалац", "публичн", "квот", "миб", "гиб", "истори"):
        if stem in query.lower():
            terms.append(stem)
    vector = str(next(iter(get_model().embed([query]))).tolist())

    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            return cur.execute("""
                SELECT document_id, version, chunk_id,
                       title, text, source_kind,
                       1 - (embedding <=> %s::vector)
                         + 0.45 * (SELECT count(*) FROM unnest(%s::text[]) term
                             WHERE strpos(lower(title || ' ' || text), term)>0) AS score
                FROM rag.chunks
                WHERE index_id = %s
                  AND status = 'current'
                  AND (
                    scope = 'public'
                    OR (scope = 'tenant' AND tenant_id = %s)
                    OR (scope = 'operator' AND tenant_id = %s
                        AND %s = 'operator')
                  )
                ORDER BY score DESC
                LIMIT %s
            """, (vector, terms, index_id, identity["tenant_id"], identity["tenant_id"], identity["role"], k)).fetchall()

if __name__ == "__main__":
    print(index_documents())
