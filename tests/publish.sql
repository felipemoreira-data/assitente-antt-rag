begin;
insert into documents(title,source_url,file_hash,storage_path,total_pages,status)
values ('old','a',repeat('a',64),'old.pdf',1,'ready'),
       ('new','a',repeat('b',64),'new.pdf',1,'pending');
insert into chunks(document_id,page_number,chunk_index,content_type,content,embedding_model,embedding)
 select id,1,0,'text','Diesel','teste','[1,2]' from documents where title='new';
set local role service_role;
do $$
declare target uuid;
begin
 select id into strict target from public.documents where title='new';
 begin
   perform public.publish_text(target,2);
 exception when raise_exception then null;
 end;
 assert exists(select from public.documents where title='old' and status='ready');
 perform public.publish_text(target,1);
 assert exists(select from public.documents where title='new' and status='ready');
 assert exists(select from public.documents where title='old' and status='archived');
 assert not has_function_privilege('authenticated','public.publish_text(uuid,integer)','execute');
end$$;
rollback;
