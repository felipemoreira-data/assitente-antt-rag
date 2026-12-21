begin;
create schema if not exists extensions;
create extension if not exists vector with schema extensions;
set local search_path = public, extensions;

create table public.documents (
 id uuid primary key default gen_random_uuid(),
 title text not null,
 source_url text not null,
 file_hash text unique not null check (file_hash ~ '^[0-9a-f]{64}$'),
 storage_path text unique not null,
 total_pages integer not null check (total_pages > 0),
 status text not null default 'pending'
   check (status in ('pending','processing','ready','failed','archived')),
 created_at timestamptz not null default now()
);
create unique index one_ready_version on documents(source_url) where status='ready';

create table public.images (
 id uuid primary key default gen_random_uuid(),
 document_id uuid not null references documents on delete cascade,
 page_number integer not null check (page_number > 0),
 storage_path text unique not null,
 image_type text not null,
 description text not null,
 metadata jsonb not null default '{}',
 unique(document_id,page_number,id)
);

create table public.chunks (
 id uuid primary key default gen_random_uuid(),
 document_id uuid not null references documents on delete cascade,
 page_number integer not null check (page_number > 0),
 image_id uuid,
 foreign key(document_id,page_number,image_id)
    references images(document_id,page_number,id),
 chunk_index integer not null check (chunk_index >= 0),
 unique(document_id,page_number,chunk_index),
 content_type text not null check(content_type in ('text','table','image','chart','ocr')),
 content text not null check(length(trim(content))>0),
 metadata jsonb not null default '{}',
 embedding_model text not null,
 embedding vector not null,
 embedding_dim integer generated always as (vector_dims(embedding)) stored,
 search_vector tsvector generated always as
    (to_tsvector('portuguese'::regconfig,content)) stored
);
create index chunks_lexical on chunks using gin(search_vector);

alter table documents enable row level security;
alter table images enable row level security;
alter table chunks enable row level security;
revoke all on documents,images,chunks from public,anon,authenticated;
grant select on documents,images,chunks to authenticated;
grant select,insert,update,delete on documents,images,chunks to service_role;

create policy read_ready on documents for select to authenticated
 using (status='ready' and (select auth.jwt())->'app_metadata'->>'antt_reader'='true');
create policy read_images on images for select to authenticated
 using (exists(select 1 from documents d where d.id=document_id));
create policy read_chunks on chunks for select to authenticated
 using (exists(select 1 from documents d where d.id=document_id));

create policy antt_read_files on storage.objects for select to authenticated
 using ((bucket_id='antt-documents' and exists
          (select 1 from documents d where d.storage_path=objects.name))
     or (bucket_id='antt-images' and exists
          (select 1 from images i where i.storage_path=objects.name)));
commit;
