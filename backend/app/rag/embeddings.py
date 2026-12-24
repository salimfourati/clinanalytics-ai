import math
from backend.app.rag.corpus import MODEL, REVISION, DIMENSION


def vector_literal(values):
    values = [float(v) for v in values]
    if len(values) != DIMENSION or not all(math.isfinite(v) for v in values):
        raise ValueError('Invalid embedding dimension or values')
    if not any(values):
        raise ValueError('Zero vector is not usable for cosine similarity')
    return '[' + ','.join(str(v) for v in values) + ']'


class Embedder:
    def __init__(self):
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(MODEL, revision=REVISION, device='cpu', trust_remote_code=False)
        if self.model.get_sentence_embedding_dimension() != DIMENSION:
            raise ValueError('Unexpected embedding dimension')

    def _encode(self, texts, prefix):
        inputs = [prefix + text for text in texts]
        if any(len(self.model.tokenizer(t, truncation=False)['input_ids']) > self.model.max_seq_length for t in inputs):
            raise ValueError('Embedding text too long; split into smaller chunks')
        return self.model.encode(inputs, batch_size=16, normalize_embeddings=True,
                                 convert_to_numpy=True, show_progress_bar=False)

    def passages(self, documents):
        return self._encode([d.passage() for d in documents], 'passage: ')

    def query(self, question):
        return self._encode([question], 'query: ')[0]
