import pytest
from pydantic import ValidationError
from backend.app.schemas.query import QueryPlan

def test_valid():
    plan = QueryPlan(status='answerable', sql='SELECT 1', explanation='Count')
    assert plan.status == 'answerable'

@pytest.mark.parametrize('status,sql', [('answerable',''), ('ambiguous','SELECT 1'),
    ('unanswerable','SELECT 1'), ('unsupported','SELECT 1'), ('unknown','')])
def test_invalid(status, sql):
    with pytest.raises(ValidationError):
        QueryPlan(status=status, sql=sql, explanation='Test')
