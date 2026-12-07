from backend.app import text_to_sql
from backend.app.schemas.query import QueryPlan
from backend.app.security.sql_validator import UnsafeSQL


class FakeProvider:
    name = 'mock'
    model = 'mock-model'

    def __init__(self, plan):
        self.plan = plan

    def generate(self, system, question):
        return self.plan


def test_nonanswerable_does_not_execute(monkeypatch):
    def fail(*args):
        raise AssertionError('SQL must not be executed')
    monkeypatch.setattr(text_to_sql, 'execute_query', fail)
    plan = QueryPlan(status='ambiguous', sql='', explanation='Quel indicateur ?')
    result = text_to_sql.analyze('Moyenne ?', None, FakeProvider(plan), 'schema')
    assert result['outcome'] == 'not_executed'


def test_scalar_is_grounded(monkeypatch):
    monkeypatch.setattr(text_to_sql, 'execute_query', lambda *args: {
        'sql': 'SELECT COUNT(*) FROM clinical.patients LIMIT 201',
        'columns': ['count'], 'rows': [[112]], 'truncated': False})
    plan = QueryPlan(status='answerable', sql='SELECT COUNT(*) FROM clinical.patients', explanation='Count')
    result = text_to_sql.analyze('Combien ?', None, FakeProvider(plan), 'schema')
    assert result['outcome'] == 'executed'
    assert result['answer'] == 'Résultat calculé : 112'
    assert result['generated_sql'] == plan.sql


def test_unsafe_is_rejected(monkeypatch):
    def reject(*args):
        raise UnsafeSQL('No mutation')
    monkeypatch.setattr(text_to_sql, 'execute_query', reject)
    plan = QueryPlan(status='answerable', sql='DELETE FROM clinical.patients', explanation='Test')
    result = text_to_sql.analyze('Supprimer', None, FakeProvider(plan), 'schema')
    assert result['outcome'] == 'rejected'
    assert 'rows' not in result
