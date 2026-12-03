# Persistence

`Repository` (repository.py) sits on a `RowStore` (stores.py):

- `InMemoryRowStore`: used in tests, same semantics (append-only tables reject overwrite, no delete method).
- `PostgresRowStore`: psycopg 3, tables in `schema.sql`.

## Running against PostgreSQL

```sh
createdb lifeos
psql lifeos -f backend/lifeos/persistence/schema.sql      # as owner/migration role
psql lifeos -c "ALTER ROLE lifeos_app PASSWORD '...'"       # set out of band
export LIFEOS_DATABASE_URL=postgresql://lifeos_app:...@localhost:5432/lifeos
export LIFEOS_TOKEN_ENCRYPTION_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
```

```python
from lifeos.persistence import postgres_repository, TokenCipher
repo = postgres_repository(token_cipher=TokenCipher.from_settings())
```

Run the app as `lifeos_app`. It has only SELECT and INSERT on `plan_versions`, `artifact_versions`, `audit_records`, `audit_record_entries`, `verification_records` and `execution_events`. Triggers also reject UPDATE, DELETE and TRUNCATE on those tables for every role.

## Audit_Records

The base row is written when the Action is requested. Approval decision, result, verification reference and fallback info are appended to `audit_record_entries` and merged onto the base record on read (later entries win). There is one Audit_Record per Action and no update path.
