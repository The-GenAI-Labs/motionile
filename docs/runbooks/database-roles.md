# Database roles

Motionile connects to Postgres with two roles ([ADR 0090](../adr/0090-migration-owner-and-dml-only-runtime-role.md)):

| Role                | Kind                  | Used by                                                                                                     | Parameter                             |
| ------------------- | --------------------- | ----------------------------------------------------------------------------------------------------------- | ------------------------------------- |
| `motionile`         | Owner of the database | The `migrate` service only: Alembic and `python -m motionile.scripts.database_roles`                        | `DATABASE_MIGRATION_URL`              |
| `motionile_app`     | Login, DML only       | `api`, `mcp`, `worker-default`, `worker-generation`, `worker-render`, the ECS render task, the seed scripts | `DATABASE_URL`, `DATABASE_DIRECT_URL` |
| `motionile_runtime` | Group (`NOLOGIN`)     | Holds the grants; `motionile_app` is a member                                                               | none                                  |

`deploy.sh` runs `database_roles apply` after every migration, so new tables are granted (also through the default privileges) and every deployment re-checks that `motionile_app` owns nothing and can change no schema. Local development and CI use one role: without `DATABASE_MIGRATION_URL` migrations use the direct runtime URL.

## 1. First setup (before the first deployment of Phase 19)

`render-env.sh` refuses to deploy until `DATABASE_MIGRATION_URL` exists, and the `migrate` service refuses to start when it connects as the same user as `DATABASE_URL`. Do these steps for staging, then for production, before merging the release that contains Phase 19 into the branch of that environment.

1. Generate a password for the runtime login (letters and digits only, so the URL needs no escaping) and store it in the password manager as `motionile-<ENV> Neon motionile_app role`:

   ```bash
   openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 40; echo
   ```

2. Create the login role as SQL from the owner connection. On Neon open the project, branch `<ENV>`, **SQL Editor**, database `motionile`, signed in as `motionile`; on RDS connect with `psql "$OWNER_URL"` from the instance. Never create it under **Roles → Add role** in the Neon Console: console roles join `neon_superuser`, which can create roles and read every table, and `database_roles apply` refuses a role with `CREATEROLE`.

   ```sql
   CREATE ROLE motionile_app WITH LOGIN PASSWORD '<RUNTIME_PASSWORD>';
   ```

   In `psql` prefer `CREATE ROLE motionile_app WITH LOGIN;` followed by `\password motionile_app`, which sends only the SCRAM verifier.

   Expected result: `CREATE ROLE`. `SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_roles WHERE rolname = 'motionile_app';` shows `f` for every attribute.

3. Write the three URLs in `infra/parameters/<ENV>-database.env` (never committed): the owner URL is the current `DATABASE_DIRECT_URL` unchanged; the two runtime URLs keep their hosts and swap the user and password.

   ```text
   DATABASE_MIGRATION_URL=postgresql://motionile:<OWNER_PASSWORD>@<ENDPOINT_ID>.<REGION_HOST>/motionile?sslmode=verify-full&channel_binding=require
   DATABASE_URL=postgresql://motionile_app:<RUNTIME_PASSWORD>@<ENDPOINT_ID>-pooler.<REGION_HOST>/motionile?sslmode=verify-full&channel_binding=require
   DATABASE_DIRECT_URL=postgresql://motionile_app:<RUNTIME_PASSWORD>@<ENDPOINT_ID>.<REGION_HOST>/motionile?sslmode=verify-full&channel_binding=require
   ```

4. Upload them with `infra/scripts/put-parameters.sh <ENV> infra/parameters/<ENV>-database.env` ([secrets-rotation.md](secrets-rotation.md#upload-owner-parameters)) and delete the file.
5. Deploy. `deploy.sh` logs `granting the runtime database role its privileges` and `database-roles: apply done for motionile_app through motionile_runtime in public, langgraph (owner motionile)`. A refusal names the problem (for example `motionile_app: has CREATEROLE` or `motionile_app: the login role does not exist`), rolls back to the previous tag and changes no grant.
6. Verify on the instance:

   ```bash
   /srv/motionile/bundle/scripts/compose.sh run --rm --no-deps migrate python -m motionile.scripts.database_roles check
   /srv/motionile/bundle/scripts/compose.sh exec -T api env | grep -c DATABASE_MIGRATION_URL
   ```

   Expected result: `database-roles: check done ...` and a count of `0`. `curl -fsS https://<API_DOMAIN>/health/ready` reports `ok`.

## 2. Rotate a password

- **Runtime role.** `ALTER ROLE motionile_app WITH PASSWORD '<NEW>';` from the owner connection (or `\password motionile_app`), then upload new `DATABASE_URL` and `DATABASE_DIRECT_URL` and redeploy with the current tag ([secrets-rotation.md](secrets-rotation.md#1-database-password-neon)). New connections fail until the redeploy finishes.
- **Owner role.** Reset the `motionile` password in the Neon Console (**Roles → motionile → Reset password**) or with `ALTER ROLE`, upload `DATABASE_MIGRATION_URL` only, and nothing needs a restart: only the next deployment's `migrate` run uses it.

## 3. Roll back to one role

Only if a defect in the grants blocks the application and a fix cannot wait.

1. Upload `DATABASE_URL` and `DATABASE_DIRECT_URL` with the owner user and password again (the values of step 3 above with `motionile:<OWNER_PASSWORD>`), and deploy a tag from before Phase 19, which neither reads `DATABASE_MIGRATION_URL` nor runs `database_roles`. A tag that contains Phase 19 refuses to migrate while the runtime URLs use the owner.
2. Then take the grants back from the owner connection:

   ```bash
   /srv/motionile/bundle/scripts/compose.sh run --rm --no-deps migrate python -m motionile.scripts.database_roles revoke --drop-group
   ```

   On a pre-Phase 19 tag the script does not exist; run the statements of `revoke_statements` in `apps/server/src/motionile/scripts/database_roles.py` through the SQL Editor instead. `DROP ROLE motionile_app;` afterwards is optional.

The script never drops a login role, and running `apply` or `revoke` twice changes nothing the second time.

## 4. Restore from a backup

A restored Neon branch or RDS instance keeps the roles of the project or instance, and the grants and default privileges live in the restored database. After pointing the parameters at it ([backups-and-restore.md](backups-and-restore.md)), the next deployment's `database_roles apply` re-checks them. A restore into a new Neon project needs step 1.2 again before that deployment.
