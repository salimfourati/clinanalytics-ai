from dataclasses import dataclass, asdict
import hashlib
import json
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[3]
MODEL = 'intfloat/multilingual-e5-small'
# Fixed checkpoint for repeatable embeddings.
REVISION = 'ada7b62be30f82b0bc5da131b0477721c8fc14e9'
MODEL_ID = MODEL + '@' + REVISION
DIMENSION = 384
TOP_K = 5

@dataclass(frozen=True)
class Document:
    id: str
    title: str
    category: str
    source: str
    content: str

    def passage(self):
        return self.title + '\n' + self.content


def load_documents(path=ROOT / 'knowledge' / 'clinical_rules.yaml'):
    data = yaml.safe_load(Path(path).read_text(encoding='utf-8'))
    docs = [Document(**entry) for entry in data['documents']]
    if not docs or len({d.id for d in docs}) != len(docs):
        raise ValueError('Empty corpus or duplicate document IDs')
    for d in docs:
        if any(not isinstance(v, str) or not v.strip() for v in asdict(d).values()):
            raise ValueError('Every document field must be nonempty text')
    return sorted(docs, key=lambda d: d.id)


def corpus_hash(docs):
    payload = json.dumps([asdict(d) for d in sorted(docs, key=lambda d:d.id)], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()
