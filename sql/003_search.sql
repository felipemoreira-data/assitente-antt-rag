begin;
create function public.search_reports(question text, selected uuid[], model_name text,
                                      query_embedding real[] default null)
returns table(chunk_id uuid, document_id uuid, document_title text, source_url text,
              page_number int, content_type text, content text, rrf_score double precision)
language sql stable security invoker set search_path = pg_catalog, extensions as $$
with terms as (
  select to_tsquery('portuguese', string_agg(quote_literal(word),' | ')) q
  from unnest(tsvector_to_array(to_tsvector('simple', left(question, 2000)))) word
), eligible as not materialized (
  select c.id,c.document_id,c.content,c.page_number,c.content_type,c.embedding,
         c.embedding_dim,c.embedding_model,c.search_vector,d.title,d.source_url
  from public.chunks c join public.documents d on d.id=c.document_id
  where d.status='ready' and d.id=any(selected) and length(trim(question))>0
), lexical as (
  select id,row_number() over w pos from eligible,terms
  where search_vector @@ q
  window w as (order by ts_rank_cd(search_vector,q) desc,id)
  order by pos limit 15
), compatible as materialized (
  select id,embedding from eligible where embedding_model=model_name
    and embedding_dim=cardinality(query_embedding)
), semantic as (
  select id,row_number() over (order by embedding <=> query_embedding::vector,id) pos
  from compatible order by pos limit 15
), scores as (
  select id,sum(1::float8/(60+pos)) score from (
    select * from lexical union all select * from semantic
  ) ranks group by id
), unique_hits as (
  select distinct on (e.document_id,e.content) e.id,e.document_id,e.title,e.source_url,
         e.page_number,e.content_type,e.content,s.score
  from scores s join eligible e using(id)
  order by e.document_id,e.content,s.score desc,e.page_number,e.id
)
select * from unique_hits order by score desc,id limit 6
$$;
revoke all on function public.search_reports(text,uuid[],text,real[]) from public,anon;
grant execute on function public.search_reports(text,uuid[],text,real[]) to authenticated;
commit;
