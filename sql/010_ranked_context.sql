begin;
-- RPC independente. Manter search_context durante a atualização do Streamlit.
create function public.ranked_context(question text, selected uuid[], model_name text,
                                      query_embedding real[] default null, balance_docs boolean default false)
returns table(chunk_id uuid, document_id uuid, document_title text, source_url text,
              page_number int, content_type text, content text, rrf_score double precision, chunk_index int)
language sql stable security invoker set search_path = pg_catalog, extensions as $$
with eligible as not materialized (
  select c.* from public.chunks c join public.documents d on d.id=c.document_id
  where d.status='ready' and d.id=any(selected) and length(trim(question))>0
), terms as materialized (
  select term,quote_literal(term)::tsquery as q
  from unnest(tsvector_to_array(to_tsvector('portuguese',left(question,2000)))) term
), matches as (
  select c.id,c.document_id,t.term,ts_rank(c.search_vector,t.q) as tf,
         count(*) over (partition by t.term) as frequency
  from terms t join eligible c on c.search_vector @@ t.q
), lexical as (
  -- Termos distintos e raros pesam mais que repetições de cabeçalhos.
  select id,document_id,sum((1 + tf) * ln(1 + (select count(*) from eligible)::float8/frequency)) as relevance
  from matches group by id,document_id
), compatible as materialized (
  select id,document_id,embedding from eligible
  where embedding_model=model_name and embedding_dim=cardinality(query_embedding)
), channels as (
  select id,document_id,0 channel,relevance from lexical
  union all
  select id,document_id,1,-(embedding <=> query_embedding::vector) from compatible
), ranks as (
  select id,document_id,row_number() over (
    partition by channel,case when balance_docs then document_id end
    order by relevance desc,id) as pos from channels
), fusion as (
  select id,document_id,sum(1::float8/(20+pos)) score
  from ranks where pos<=30 group by id,document_id
), dedup as (
  select distinct on (f.document_id,md5(c.content)) f.id,f.document_id,c.page_number,f.score
  from fusion f join public.chunks c on c.id=f.id
  order by f.document_id,md5(c.content),f.score desc,c.page_number,f.id
), per_page as (
  select *,row_number() over (partition by document_id,page_number order by score desc,id) as page_pos
  from dedup
), ordered as (
  select *,row_number() over (partition by document_id order by score/page_pos desc,id) as doc_pos
  from per_page where page_pos<=2
), shortlist as materialized (
  select id,row_number() over (order by case when balance_docs then doc_pos end,
                                      score/page_pos desc,id) as pos,score
  from ordered order by pos limit 12
), continuation as (
  -- Até duas passagens na virada de página, incluindo o início da frase.
  select c.id as head,n.id as tail,min(s.pos) as pos
  from shortlist s join public.chunks a on a.id=s.id
  join lateral (
    select z.id,z.document_id,z.page_number,z.content,z.search_vector from public.chunks z
    where z.document_id=a.document_id and z.page_number=a.page_number and z.content_type='text'
    order by z.chunk_index desc limit 1
  ) c on true
  join public.chunks n on n.document_id=c.document_id and n.page_number=c.page_number+1
    and n.chunk_index=0 and n.content_type='text'
  where s.pos<=4 and a.content_type='text'
    and regexp_replace(c.content,'\s+[0-9]+\s*$','') ~ '[[:alpha:],-]\s*$'
    and exists(select from terms t where c.search_vector @@ t.q)
    and not exists(select from shortlist x where x.id=n.id)
  group by c.id,n.id order by min(s.pos) limit 2
), final as (
  select id,pos,score from shortlist
  union all
  select pair.id,min((case when balance_docs then 8 + c.pos * 0.2 else c.pos end)+pair.offset_pos),null::float8
  from continuation c cross join lateral (values (c.head,0.1),(c.tail,0.2)) pair(id,offset_pos)
  where not exists(select from shortlist s where s.id=pair.id)
  group by pair.id
)
select c.id,c.document_id,d.title,d.source_url,c.page_number,c.content_type,c.content,o.score,c.chunk_index
from final o join public.chunks c on c.id=o.id join public.documents d on d.id=c.document_id
order by o.pos,o.id
limit 12
$$;
revoke all on function public.ranked_context(text,uuid[],text,real[],boolean) from public,anon;
grant execute on function public.ranked_context(text,uuid[],text,real[],boolean) to authenticated,service_role;
commit;
