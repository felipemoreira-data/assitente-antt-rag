begin;
create function public.search_context(question text, selected uuid[], model_name text,
                                      query_embedding real[] default null)
returns table(chunk_id uuid, document_id uuid, document_title text, source_url text,
              page_number int, content_type text, content text, rrf_score double precision, chunk_index int)
language sql stable security invoker set search_path = pg_catalog, extensions as $$
with base as materialized (
  select chunk_id as id, rrf_score as score, ordinality as pos
  from public.search_reports(question,selected,model_name,query_embedding) with ordinality
), focus as (
  select phraseto_tsquery('portuguese', substring(lower(left(question,2000))
    from '^(?:quais|liste|enumere) +(?:(?:são|os|as|o|a) +)*([[:alpha:]]{3,} +[[:alpha:]]{3,})')) q
), extra as (
  select c.id, 7 as pos, null::float8 as score
  from public.chunks c cross join focus f
  where c.document_id=any(selected) and c.content_type='text'
    and c.search_vector @@ f.q and exists(select from base)
    and c.content ~* '(compreende|composto|composta|seguintes|incluem|difere)'
    and not exists(select from base b where b.id=c.id)
  order by ts_rank_cd(c.search_vector,f.q) desc,c.id limit 2
), anchors as (
  select id,pos,score from base union all select id,pos,score from extra
), candidates as (
  select * from anchors union all
  select n.id, case when a.pos=7 then 8 else 10+a.pos end, null::float8
  from anchors a join public.chunks c on c.id=a.id
  join public.chunks n on n.document_id=c.document_id and n.page_number=c.page_number
    and n.chunk_index=c.chunk_index+1 and n.content_type=c.content_type
  where c.content_type in ('text','table')
    and not exists(select from anchors x where x.id=n.id)
)
select c.id,c.document_id,d.title,d.source_url,c.page_number,c.content_type,c.content,k.score,c.chunk_index
from candidates k join public.chunks c on c.id=k.id
join public.documents d on d.id=c.document_id
where d.status='ready' and c.document_id=any(selected)
order by k.pos,c.id limit 12
$$;
revoke all on function public.search_context(text,uuid[],text,real[]) from public,anon;
grant execute on function public.search_context(text,uuid[],text,real[]) to authenticated;
commit;
