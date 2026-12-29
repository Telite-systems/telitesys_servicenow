-- Two logins: the owner runs migrations, the app login has no ownership and no bypass.
-- psql -v owner_password=... -v app_password=... -v dbname=... -f scripts/db-init.sql
SELECT 'CREATE ROLE telite_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'telite_owner') \gexec
SELECT 'CREATE ROLE telite_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'telite_app') \gexec
ALTER ROLE telite_owner PASSWORD :'owner_password';
ALTER ROLE telite_app PASSWORD :'app_password';
SELECT format('CREATE DATABASE %I OWNER telite_owner', :'dbname')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'dbname') \gexec
\connect :dbname
CREATE EXTENSION IF NOT EXISTS pg_trgm;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT ALL ON SCHEMA public TO telite_owner;
GRANT USAGE ON SCHEMA public TO telite_app;
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'dbname') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO telite_app, telite_owner', :'dbname') \gexec
