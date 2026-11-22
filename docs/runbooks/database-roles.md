# Database roles

Motionile connects to Postgres with two roles ([ADR 0090](../adr/0090-migration-owner-and-dml-only-runtime-role.md)):

| Role                | Kind                  | Used by                                                                                                     | Parameter                                                      |
| ------------------- | --------------------- | ----------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------- |
| `motionile`         | Owner of the database | The `migrate` service only: Alembic and `python -m motionile.scripts.database_roles`                        | `/motionile-deploy/<ENV>/DATABASE_MIGRATION_URL` (deploy role) |
| `motionile_app`     | Login, DML only       | `api`, `mcp`, `worker-default`, `worker-generation`, `worker-render`, the ECS render task, the seed scripts | `/motionile/<ENV>/DATABASE_URL`, `DATABASE_DIRECT_URL`         |
| `motionile_runtime` | Group (`NOLOGIN`)     | Holds the grants; `motionile_app` is a member                                                               | none                                                           |

The RDS master user (`motionile_admin`, password in Secrets Manager, rotated by RDS) and the Neon console role are never used by the application or by migrations: they only create `motionile`.

`deploy.sh` runs `database_roles apply` after every migration, so new tables are granted (also through the default privileges), the append-only tables keep only `SELECT, INSERT`, and every deployment re-checks that `motionile_app` owns nothing, can change no schema and belongs to no other role. Local development and CI use one role: without `DATABASE_MIGRATION_URL` migrations use the direct runtime URL.

The owner URL is a deploy-only parameter: only the deploy roles, the GitHub OIDC deploy role and, while GitHub Actions is unavailable, the CodeBuild release role ([ADR 0093](../adr/0093-codebuild-delivery-and-production-first-launch.md)), can read `/motionile-deploy/<ENV>/`, the instance role cannot. The deploy workflow or the CodeBuild release fetches it and pipes it into `deploy.sh`, which writes `/srv/motionile/.env.migrate` for the migrate runs and deletes it when the deployment ends.

## 1. First setup (before the first deployment of Phase 19)

`deploy.sh` refuses to run without the owner URL on its standard input, `render-env.sh` refuses to run while `/motionile/<ENV>/DATABASE_MIGRATION_URL` exists, and the `migrate` service refuses to start when it connects as the same user as `DATABASE_URL`. Do these steps for staging, then for production, before merging the release that contains Phase 19 into the branch of that environment.

### 1.1 RDS (production and staging, `enable_rds = true`)

1. Generate two passwords (letters and digits only, so the URLs need no escaping) and store them in the password manager as `motionile-<ENV> RDS motionile owner` and `motionile-<ENV> RDS motionile_app role`:

   ```bash
   openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 40; echo
   ```

2. Connect as the master user from the instance (`aws ssm start-session --target <INSTANCE_ID>`). Read the master password from the secret of `tofu output -raw database_master_secret_arn` in the AWS console (**Secrets Manager → Retrieve secret value**), never on a command line:

   ```bash
   docker run --rm -it -v /srv/motionile/certs:/certs:ro postgres:17 \
     psql "host=<RDS_ENDPOINT> dbname=postgres user=motionile_admin sslmode=verify-full sslrootcert=/certs/rds-global-bundle.pem"
   ```

   Copy the bundle to `/srv/motionile/certs/` first from a running image: `docker cp "$(docker create <API_IMAGE>)":/etc/motionile/certs/rds-global-bundle.pem /srv/motionile/certs/`.

3. As the master user, create the owner and hand it the database that RDS created (`motionile`, owned by the master user until now). `CREATEROLE` lets it create and administer `motionile_runtime` and `motionile_app` (PostgreSQL 17 gives the creator `ADMIN OPTION` on the roles it creates); it gets no `rds_superuser`:

   ```sql
   CREATE ROLE motionile WITH LOGIN CREATEROLE;
   \password motionile
   GRANT motionile TO motionile_admin;
   ALTER DATABASE motionile OWNER TO motionile;
   \c motionile
   ALTER SCHEMA public OWNER TO motionile;
   CREATE EXTENSION IF NOT EXISTS vector;
   CREATE EXTENSION IF NOT EXISTS citext;
   CREATE EXTENSION IF NOT EXISTS pgcrypto;
   CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
   ```

   `GRANT motionile TO motionile_admin` is what lets a non-superuser master hand its database to `motionile`. Every schema the migrations create (`langgraph`) then belongs to `motionile`. Expected result: `\l motionile` shows owner `motionile`, and `\dn` shows `public` owned by `motionile`. `database_roles apply` checks both on every deployment.

4. Reconnect as `motionile` (`user=motionile` in the same `psql` command) and create the runtime login. Creating it as `motionile`, not as the master user, makes `motionile` its administrator:

   ```sql
   CREATE ROLE motionile_app WITH LOGIN;
   \password motionile_app
   ```

   Expected result: `SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_roles WHERE rolname = 'motionile_app';` shows `f` for every attribute, and `SELECT r.rolname FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid WHERE m.member = 'motionile_app'::regrole;` returns no row.

5. Write the three URLs in `infra/parameters/<ENV>-database.env` (never committed). RDS has no pooler, so both runtime URLs are the direct endpoint:

   ```text
   DATABASE_MIGRATION_URL=postgresql://motionile:<OWNER_PASSWORD>@<RDS_ENDPOINT>:5432/motionile?sslmode=verify-full
   DATABASE_URL=postgresql://motionile_app:<RUNTIME_PASSWORD>@<RDS_ENDPOINT>:5432/motionile?sslmode=verify-full
   DATABASE_DIRECT_URL=postgresql://motionile_app:<RUNTIME_PASSWORD>@<RDS_ENDPOINT>:5432/motionile?sslmode=verify-full
   ```

   OpenTofu writes `DATABASE_CA_CERT_PATH=/etc/motionile/certs/rds-global-bundle.pem` and `DATABASE_STATEMENT_CACHE_SIZE=100` itself; upload neither. The image build downloads that bundle from AWS and checks it against the sha256 pinned in `apps/server/Dockerfile` (see section 1.4).

### 1.2 Neon

1. Generate the runtime password as in 1.1 step 1.
2. Create the login role as SQL from the owner connection: the Neon project, branch `<ENV>`, **SQL Editor**, database `motionile`, signed in as `motionile`. Never create it under **Roles → Add role** in the Neon Console: console roles join `neon_superuser`, which can create roles and read every table, and `database_roles apply` refuses any membership but `motionile_runtime`.

   ```sql
   CREATE ROLE motionile_app WITH LOGIN PASSWORD '<RUNTIME_PASSWORD>';
   ```

3. Write the three URLs in `infra/parameters/<ENV>-database.env`: the owner URL is the current `DATABASE_DIRECT_URL` unchanged; the two runtime URLs keep their hosts and swap the user and password.

   ```text
   DATABASE_MIGRATION_URL=postgresql://motionile:<OWNER_PASSWORD>@<ENDPOINT_ID>.<REGION_HOST>/motionile?sslmode=verify-full&channel_binding=require
   DATABASE_URL=postgresql://motionile_app:<RUNTIME_PASSWORD>@<ENDPOINT_ID>-pooler.<REGION_HOST>/motionile?sslmode=verify-full&channel_binding=require
   DATABASE_DIRECT_URL=postgresql://motionile_app:<RUNTIME_PASSWORD>@<ENDPOINT_ID>.<REGION_HOST>/motionile?sslmode=verify-full&channel_binding=require
   ```

### 1.3 Upload, deploy and verify (both)

1. Apply OpenTofu for the environment. It creates the KMS key `alias/motionile-<ENV>-deploy-parameters`, which only the GitHub deploy role may use to decrypt, lets the deploy role read `/motionile-deploy/<ENV>/DATABASE_MIGRATION_URL`, and adds the instance role's explicit denials on `/motionile-deploy/*` and the other environment's parameters.
2. Upload the file with `infra/scripts/put-parameters.sh <ENV> infra/parameters/<ENV>-database.env` ([secrets-rotation.md](secrets-rotation.md#upload-owner-parameters)): it prints `stored /motionile-deploy/<ENV>/DATABASE_MIGRATION_URL` and `stored /motionile/<ENV>/DATABASE_URL`, and encrypts the first with the deploy-parameter key (`--key-id`). Nobody but the deploy role can read it back, so keep the owner URL in the password manager. Delete the file.
3. If an earlier Phase 19 build stored the owner URL under the instance path, delete it: `aws ssm delete-parameter --name /motionile/<ENV>/DATABASE_MIGRATION_URL`. Until then `render-env.sh` stops with `DATABASE_MIGRATION_URL is deploy-only`.
4. Deploy. `deploy.sh` logs `granting the runtime database role its privileges` and `database-roles: apply done for motionile_app through motionile_runtime in public, langgraph (owner motionile, 6 append-only tables)`. A refusal names the problem, for example `the migration owner motionile does not own database motionile; as the master user run ALTER DATABASE motionile OWNER TO motionile`, `motionile_app: is a member of role rds_superuser` or `motionile_app: the login role does not exist`. It changes no grant, restores the previous `.env` and restarts nothing: the running containers keep their old URLs.
5. Verify on the instance:

   ```bash
   /srv/motionile/bundle/scripts/compose.sh exec -T api env | grep -c DATABASE_MIGRATION_URL
   test ! -e /srv/motionile/.env.migrate && echo absent
   ```

   Expected result: a count of `0` and `absent`. `curl -fsS https://<API_DOMAIN>/health/ready` reports `ok`.

6. Prove from your machine that the instance role cannot read the owner URL or the other environment's parameters (`<OTHER_ENV>` is `production` when `<ENV>` is `staging`, and the reverse):

   ```bash
   account=$(aws sts get-caller-identity --query Account --output text)
   region=ap-south-1
   aws iam simulate-principal-policy \
     --policy-source-arn "arn:aws:iam::${account}:role/motionile-<ENV>-instance" \
     --action-names ssm:GetParameter ssm:GetParameters ssm:GetParametersByPath \
     --resource-arns \
       "arn:aws:ssm:${region}:${account}:parameter/motionile-deploy/<ENV>/DATABASE_MIGRATION_URL" \
       "arn:aws:ssm:${region}:${account}:parameter/motionile/<OTHER_ENV>/DATABASE_URL" \
       "arn:aws:ssm:${region}:${account}:parameter/motionile/<ENV>/DATABASE_URL" \
     --query 'EvaluationResults[].[EvalActionName, EvalResourceName, EvalDecision]' --output table
   ```

   Expected result: `explicitDeny` for every row on the two first resources, and `allowed` for `ssm:GetParameter` and `ssm:GetParameters` on `/motionile/<ENV>/DATABASE_URL`. `aws kms get-key-policy --key-id alias/motionile-<ENV>-deploy-parameters --policy-name default` shows `kms:Decrypt` granted to `motionile-<ENV>-github-deploy` only.

### 1.4 Confirm the pinned RDS CA bundle (once, and after every AWS rotation)

Both images get the RDS CA bundle from the `rds-ca` stage of `apps/server/Dockerfile`, which downloads it from AWS at build time and fails the build when its sha256 differs from the `RDS_CA_BUNDLE_SHA256` build argument. No copy is committed. Before the first RDS deployment, confirm the pinned value with a direct download from a machine with normal internet access:

```bash
curl -sS https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem | sha256sum
grep RDS_CA_BUNDLE_SHA256= apps/server/Dockerfile
```

Expected result: the same 64-character hash twice. When AWS rotates the bundle, image builds fail with `RDS CA bundle sha256 ... does not match the pinned ...`; run the same `curl` command, check AWS's announcement of the rotation, and change only the default of `RDS_CA_BUNDLE_SHA256` in a pull request.

## 2. Run a check or a revoke by hand

The host cannot read the owner URL, so an operator pastes it for one run, in a Session Manager shell on the instance as `deploy`, and the file is removed when the subshell exits, whatever happens. Paste it from the password manager (`motionile-<ENV> ... motionile owner`); neither the instance nor your own AWS credentials can decrypt `/motionile-deploy/<ENV>/DATABASE_MIGRATION_URL`, whose KMS key lets only the GitHub deploy role decrypt:

```bash
IFS= read -rs owner_url
(
  umask 077
  trap 'rm -f /srv/motionile/.env.migrate' EXIT
  printf "DATABASE_MIGRATION_URL='%s'\n" "$owner_url" > /srv/motionile/.env.migrate
  /srv/motionile/bundle/scripts/compose.sh run --rm --no-deps migrate python -m motionile.scripts.database_roles check
)
unset owner_url
test ! -e /srv/motionile/.env.migrate && echo absent
```

Expected result: `database-roles: check done ...` and `absent`. The value is single-quoted as in the file `deploy.sh` writes; a URL with a single quote is refused there too.

## 3. Rotate a password

- **Runtime role.** `ALTER ROLE motionile_app WITH PASSWORD '<NEW>';` from the owner connection (or `\password motionile_app`), then upload new `DATABASE_URL` and `DATABASE_DIRECT_URL` and redeploy with the current tag ([secrets-rotation.md](secrets-rotation.md#1-database-password-neon)). New connections fail until the redeploy finishes.
- **Owner role.** `\password motionile` as the master user on RDS, or **Roles → motionile → Reset password** in the Neon Console, then upload `DATABASE_MIGRATION_URL` only. Nothing needs a restart: only the next deployment's `migrate` run uses it.
- **RDS master.** RDS rotates it in Secrets Manager; nothing in Motionile uses it.

## 4. Recover from a failed cut-over

A deployment that fails before its restart (migration, grants, a seed) leaves the old containers running with the previous `.env`, which `deploy.sh` restores; the log ends with `no service was restarted; they keep running <TAG> with the previous environment`. Fix the cause (usually step 1.1 or 1.2) and deploy again. Only a failure after the restart (health checks) starts the previous tag, again with the previous `.env`.

## 5. Roll back to one role

Only if a defect in the grants blocks the application and a fix cannot wait.

1. Upload `DATABASE_URL` and `DATABASE_DIRECT_URL` with the owner user and password again (the values of step 1 with `motionile:<OWNER_PASSWORD>`), and deploy a tag from before Phase 19, which neither reads `DATABASE_MIGRATION_URL` nor runs `database_roles`. A tag that contains Phase 19 refuses to migrate while the runtime URLs use the owner.
2. Then take the grants back from the owner connection as in section 2, with `revoke --drop-group` instead of `check`. On a pre-Phase 19 tag the script does not exist; run the statements of `revoke_statements` in `apps/server/src/motionile/scripts/database_roles.py` through `psql` or the SQL Editor instead. `DROP ROLE motionile_app;` afterwards is optional.

The script never drops a login role, and running `apply` or `revoke` twice changes nothing the second time.

## 6. Restore from a backup

A restored Neon branch or RDS instance keeps the roles of the project or instance, and the grants and default privileges live in the restored database. After pointing the parameters at it ([backups-and-restore.md](backups-and-restore.md)), the next deployment's `database_roles apply` re-checks them. A restore into a new Neon project or a new RDS instance needs step 1.1 or 1.2 again before that deployment.
