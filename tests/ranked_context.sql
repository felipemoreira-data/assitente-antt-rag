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
insert into chunks(document_id,page_number,chunk_index,content_type,content,embedding_model,embedding)
 select id,8,0,'text','conforme o relatório.','m','[1,0]' from documents;
set local role authenticated;
set local request.jwt.claims='{}';
do $$begin
 assert not exists(select from ranked_context('custos',array[md5('1')::uuid],null));
end$$;
set local request.jwt.claims='{"app_metadata":{"antt_reader":true}}';
do $$
declare ids uuid[] := array[md5('1')::uuid,md5('2')::uuid,md5('3')::uuid];
sig text := 'public.ranked_context(text,uuid[],text,real[],boolean)';
begin
 assert not has_function_privilege('anon',sig,'execute');
 assert has_function_privilege('service_role',sig,'execute');
 assert not exists(select from ranked_context('custos','{}',null));
 assert not exists(select from ranked_context('xyz',ids,'m',array[1,0,0]));
 assert not exists(select from ranked_context('xyz',ids,'outro',array[1,0]));
 assert not exists(select from ranked_context('custos',ids[2:3],'m',array[1,0]) where document_id<>ids[2]);
 assert (select count(distinct document_id) from
   (select document_id from ranked_context('custos',ids,'m',array[1,0],true) limit 2) t)=2;
 assert (select count(*)=12 and count(distinct chunk_id)=12 from ranked_context('custos',ids,'m',array[1,0]));
 assert exists(select from ranked_context('roubo',ids[1:1],null) where page_number=8);
end$$;
rollback;
