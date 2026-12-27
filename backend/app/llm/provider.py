import os
from typing import Protocol
from backend.app.config import required
from backend.app.schemas.query import QueryPlan

class LLMProvider(Protocol):
    name: str
    model: str
    def generate(self, system: str, question: str) -> QueryPlan: ...

class GeminiProvider:
    name = 'gemini'
    def __init__(self):
        from google import genai
        from backend.app.llm.retry import gemini_http_options
        self.last_usage = {}
        self.model = os.getenv('GEMINI_MODEL', 'gemini-3.1-flash-lite')
        self.client = genai.Client(api_key=required('GEMINI_API_KEY'), vertexai=False,
            http_options=gemini_http_options())

    def generate(self, system: str, question: str) -> QueryPlan:
        from google.genai import types
        response = self.client.models.generate_content(
            model=self.model, contents=question,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type='application/json',
                response_schema=QueryPlan,
                temperature=0,
            ),
        )
        usage = response.usage_metadata
        self.last_usage = {
            'input_tokens': getattr(usage, 'prompt_token_count', None),
            'output_tokens': getattr(usage, 'candidates_token_count', None),
            'total_tokens': getattr(usage, 'total_token_count', None),
        }
        if not response.text:
            raise RuntimeError('Empty or blocked model response')
        return QueryPlan.model_validate_json(response.text)

class OllamaProvider:
    name = 'ollama'
    def __init__(self):
        self.last_usage = {}
        self.model = os.getenv('OLLAMA_MODEL', 'qwen2.5-coder:7b')
        if self.model.endswith('-cloud') or ':cloud' in self.model:
            raise ValueError('Choose a downloaded local model, not an Ollama cloud model')

    def generate(self, system: str, question: str) -> QueryPlan:
        import httpx
        response = httpx.post('http://127.0.0.1:11434/api/chat', json={
            'model': self.model, 'stream': False,
            'format': QueryPlan.model_json_schema(),
            'messages': [{'role': 'system', 'content': system},
                         {'role': 'user', 'content': question}],
            'options': {'temperature': 0, 'num_ctx': 8192},
        }, timeout=180, trust_env=False)
        response.raise_for_status()
        data = response.json()
        self.last_usage = {'input_tokens': data.get('prompt_eval_count'),
                           'output_tokens': data.get('eval_count')}
        return QueryPlan.model_validate_json(data['message']['content'])

def get_provider() -> LLMProvider:
    name = os.getenv('LLM_PROVIDER', 'gemini').lower()
    if name == 'gemini':
        return GeminiProvider()
    if name == 'ollama':
        return OllamaProvider()
    raise ValueError(f'Unsupported LLM_PROVIDER: {name}')
