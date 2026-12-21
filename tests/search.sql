begin;
insert into documents(id,title,source_url,file_hash,storage_path,total_pages,status)
 select md5(i::text)::uuid,i::text,i::text,repeat(i::text,64),i::text,2,
 case when i=3 then 'pending' else 'ready' end from generate_series(1,3) i;
insert into chunks(document_id,page_number,chunk_index,content_type,content,embedding_model,embedding)
 select id,1,0,'text','Preço do diesel','m','[1,0]' from documents;
insert into chunks(document_id,page_number,chunk_index,content_type,content,embedding_model,embedding)
 values (md5('1')::uuid,2,1,'text','Preço do diesel','m','[1,0]'),
 (md5('1')::uuid,2,2,'text','Frete rodoviário','m','[0,1]'),
 (md5('1')::uuid,2,3,'text','Outra dimensão','m','[1,2,3]'),
 (md5('1')::uuid,2,4,'text','Outro modelo','x','[1,0]');
set local role authenticated;
set local request.jwt.claims='{}';
do $$begin
 assert not exists(select from public.search_reports('diesel',array[md5('1')::uuid],'m'));
end$$;
set local request.jwt.claims='{"app_metadata":{"antt_reader":true}}';
do $$
declare ids uuid[] := array[md5('1')::uuid,md5('3')::uuid];
begin
 assert not has_function_privilege('anon','public.search_reports(text,uuid[],text,real[])','execute');
 assert (select count(*) from public.search_reports('diesel',ids,null))=1;
 assert not exists(select from public.search_reports('diesel','{}','m',array[1,0]));
 assert (select count(*) from public.search_reports('diesel',ids,'m',array[1,0]))=2;
 assert (select rrf_score>0.03 and document_title='1' and content='Preço do diesel'
         from public.search_reports('qual o diesel?',ids,'m',array[1,0]) limit 1);
end$$;
rollback;
