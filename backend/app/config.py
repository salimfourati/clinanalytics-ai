import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / '.env')

def required(name: str) -> str:
    value = os.getenv(name, '').strip()
    if not value or value in {'change_me', 'your_free_tier_key'}:
        raise RuntimeError(f'Missing configuration: {name}')
    return value

ALLOWED_TABLES = frozenset({
    'patients', 'organizations', 'encounters', 'conditions',
    'observations', 'observation_components',
})
MAX_ROWS = 200
MAX_SQL_LENGTH = 12000
MAX_QUESTION_LENGTH = 2000
