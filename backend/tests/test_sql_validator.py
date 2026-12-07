import pytest
from backend.app.security.sql_validator import validate_sql, UnsafeSQL

@pytest.mark.parametrize('query', [
    'SELECT COUNT(*) AS n FROM clinical.patients',
    'SELECT gender, COUNT(*) AS n FROM clinical.patients GROUP BY gender ORDER BY n DESC',
    'SELECT COUNT(DISTINCT patient_id) FROM clinical.encounters',
    "SELECT ROUND(AVG(numeric_value), 2) FROM clinical.observations WHERE code = '8302-2'",
    'SELECT COUNT(*) FROM clinical.encounters e JOIN clinical.patients p ON e.patient_id=p.patient_id',
    'SELECT COUNT(*) FROM clinical.patients WHERE deceased_at IS NOT NULL',
])
def test_allowed(query):
    assert validate_sql(query)

@pytest.mark.parametrize('query', [
    'DELETE FROM clinical.patients', "UPDATE clinical.patients SET gender='x'",
    'DROP TABLE clinical.patients', 'SELECT COUNT(*) FROM clinical.patients; DELETE FROM clinical.patients',
    'SELECT COUNT(*) FROM pg_catalog.pg_roles', 'SELECT COUNT(*) FROM patients',
    'SELECT * FROM clinical.patients', 'SELECT p.* FROM clinical.patients p',
    'SELECT pg_sleep(5) FROM clinical.patients', "SELECT set_config('statement_timeout','0',false) FROM clinical.patients",
    "SELECT pg_read_file('/etc/passwd') FROM clinical.patients",
    'SELECT COUNT(*) INTO temp_copy FROM clinical.patients',
    'SELECT patient_id FROM clinical.patients FOR UPDATE',
    'WITH x AS (DELETE FROM clinical.patients RETURNING patient_id) SELECT COUNT(*) FROM x',
    'SELECT patient_id FROM clinical.patients UNION SELECT rolname FROM pg_catalog.pg_roles',
    'SELECT COUNT(*) FROM clinical.patients /* comment */',
    'SELECT COUNT(*) FROM clinical.patients CROSS JOIN clinical.encounters',
    'SELECT COUNT(*) FROM clinical.patients LIMIT 2+3',
    'SELECT (SELECT COUNT(*) FROM clinical.patients) FROM clinical.patients',
    'SELECT COUNT(*) FROM clinical.patients OFFSET 5',
])
def test_rejected(query):
    with pytest.raises(UnsafeSQL):
        validate_sql(query)

def test_cap():
    assert validate_sql('SELECT patient_id FROM clinical.patients LIMIT 9999').endswith('LIMIT 201')
    assert validate_sql('SELECT patient_id FROM clinical.patients LIMIT 5').endswith('LIMIT 5')
