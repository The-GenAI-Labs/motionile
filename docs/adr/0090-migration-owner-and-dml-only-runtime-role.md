# 90. Migration owner and a DML-only runtime role

- Status: Accepted
- Date: 2026-11-16
- Refines: [ADR 0002](0002-postgres-backed-job-queue.md)

## Context

Every process connected to Postgres as the role that owns the schema: the same credentials ran `alembic upgrade head` and served requests. A SQL injection, a compromised dependency or a leaked `DATABASE_URL` could therefore drop or alter tables, disable the append-only triggers that guard `audit_log`, `credit_ledger` and `moderation_events`, or change grants. ASVS 5.0 V13.2.2 asks that components connect with the least privileges they need. The application only reads and writes rows; it never runs DDL at runtime (LangGraph's `setup()` is never called, the checkpoint tables come from migration `0007`, and procrastinate's schema from migration `0001`).

Roles are cluster objects, not schema objects. Creating them in an Alembic migration would make a schema migration depend on cluster privileges (`CREATEROLE`), tie a role name to every database restored from a backup, and make `alembic downgrade` drop a role that other databases may use. Neon also adds roles created in its console to `neon_superuser`, which can create roles and read every table, so such a role is not least privilege.

## Decision

- **Two connections.** `DATABASE_MIGRATION_URL` (`DatabaseSettings.migration_url`, a `SecretStr`) is the owner role, used only by Alembic (`sqlalchemy_migration_url`) and by `motionile.scripts.database_roles`. `DATABASE_URL` and `DATABASE_DIRECT_URL` are a DML-only login role (`motionile_app` by convention) used by the API, the MCP server, every worker, the job queue and the LangGraph checkpointer (`libpq_direct_url`). Without `DATABASE_MIGRATION_URL`, migrations fall back to the direct runtime URL, which keeps local development and CI on one role.
- **No migration.** The privileges are managed by `python -m motionile.scripts.database_roles`, run by `deploy.sh` in the `migrate` container after `alembic upgrade head` and before any seed:
  - `apply` creates the `NOLOGIN` group role `motionile_runtime` if it is missing; grants it `CONNECT`, `USAGE` on the `public` and `langgraph` schemas, `SELECT, INSERT, UPDATE, DELETE` on all their tables, `USAGE, SELECT` on their sequences and `EXECUTE` on their functions; sets `ALTER DEFAULT PRIVILEGES FOR ROLE <owner>` for the same privileges on future tables, sequences and functions, so a table created by a later migration is granted without another step; and grants the group to every login role named by `DATABASE_URL` and `DATABASE_DIRECT_URL`. Every statement is idempotent and the whole run is one transaction.
  - It then verifies each runtime login and refuses the deploy (rolled back, non-zero exit) when the login is missing, holds `SUPERUSER`, `CREATEROLE`, `CREATEDB`, `BYPASSRLS` or `REPLICATION`, owns or can act as the owner of an application schema or relation, may `CREATE` in an application schema, lacks DML on any application table, or holds `TRUNCATE`, `REFERENCES` or `TRIGGER`. `check` runs only the verification.
  - `revoke` reverses `apply` (membership, default privileges, object and schema privileges, `CONNECT`), and `--drop-group` also drops the group role. It never drops a login role.
  - The login role itself is created once by the owner with a password, as SQL from the owner connection (`CREATE ROLE motionile_app WITH LOGIN PASSWORD ...`), never in the Neon console (`docs/runbooks/database-roles.md`). The script never handles passwords.
- **The owner URL never reaches a runtime process.** `deploy/scripts/render-env.sh` writes `DATABASE_MIGRATION_URL` to `/srv/motionile/.env.migrate` (mode 600) instead of the shared `.env`; only the `migrate` service lists that file in `env_file`, and it runs with `APP_ROLE=migrator`. The ECS render task names only `DATABASE_URL` and `DATABASE_DIRECT_URL`.
- **Deployment checks.** `Settings.deployment_problems()` refuses, in staging and production, a runtime process (`APP_ROLE` `service` or `render_worker`) that has `DATABASE_MIGRATION_URL` set, a migrator without it, a migrator whose runtime URLs connect as the owner's user name, and any of the three URLs without `sslmode=verify-full`. Whether a runtime role owns the schema cannot be read from the settings alone; the cheap static check is the user-name comparison, and the ownership check runs against the database on every deploy through `database_roles apply`.

## Consequences

- A compromised runtime connection can read and change rows, but cannot change the schema, the triggers or the grants, and cannot truncate tables. The append-only triggers are now a control the runtime cannot remove.
- The owner creates the login role and the `DATABASE_MIGRATION_URL` parameter before the first deploy that contains this change; `render-env.sh` refuses to deploy without the parameter. `docs/runbooks/database-roles.md` holds the cut-over, the password rotation and the rollback.
- The render worker still uses the same runtime role as the API (residual risk 30 narrows from the owner role to DML); a separate render role remains in the roadmap.
