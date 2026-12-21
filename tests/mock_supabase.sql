-- Executar exclusivamente em PostgreSQL descartável vazio com pgvector disponível.
create role anon; create role authenticated; create role service_role bypassrls;
create schema auth; create schema storage;
create function auth.jwt() returns jsonb language sql stable as $$select current_setting('request.jwt.claims',true)::jsonb$$;
create table storage.objects(bucket_id text,name text);
alter table storage.objects enable row level security;
grant usage on schema auth,storage to authenticated;
grant select on storage.objects to authenticated;
create schema if not exists extensions;
grant usage on schema extensions to authenticated;
