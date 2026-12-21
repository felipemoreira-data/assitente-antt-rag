begin;
insert into documents(id,title,source_url,file_hash,storage_path,total_pages,status)
 select md5(i::text)::uuid,i::text,i::text,repeat(i::text,64),i::text,8,
 case when i=3 then 'pending' else 'ready' end from generate_series(1,3) i;
insert into chunks(document_id,page_number,chunk_index,content_type,content,embedding_model,embedding)
 select d.id,i,0,'table',repeat('custos fixos frete ',10)||i,'m','[1,0]'
 from documents d cross join generate_series(1,6) i;
insert into chunks(document_id,page_number,chunk_index,content_type,content,embedding_model,embedding)
 select id,7,0,'text','Custo fixo compreende os seguintes elementos','m','[1,0]'::extensions.vector from documents
 union all select id,7,1,'text','risco de acidente e roubo','m','[1,0]'::extensions.vector from documents;
set local role authenticated;
set local request.jwt.claims='{}';
do $$begin
 assert not exists(select from search_context('Quais custos fixos?',array[md5('1')::uuid],null));
end$$;
set local request.jwt.claims='{"app_metadata":{"antt_reader":true}}';
do $$
declare ids uuid[] := array[md5('1')::uuid,md5('3')::uuid];
q text := 'Quais custos fixos entram no frete?';
begin
 assert not has_function_privilege('anon','public.search_context(text,uuid[],text,real[])','execute');
 assert not exists(select from search_reports(q,ids,null) where page_number=7);
 assert (select count(*) from search_context(q,ids,null) where page_number=7)=2;
 assert not exists(select from search_context(q,ids,'m',array[1,0]) where document_id<>ids[1]);
 assert not exists(select from search_context(q,'{}',null));
end$$;
rollback;
