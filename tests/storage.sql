-- Somente em banco descartável com storage.objects simulado.
begin;
insert into documents(title,source_url,file_hash,storage_path,total_pages,status)
values ('A','a',repeat('a',64),'a.pdf',1,'ready'),
       ('B','b',repeat('b',64),'b.pdf',1,'processing');
insert into images(document_id,page_number,storage_path,image_type,description)
 select id,1,title||'.png','chart','Diesel' from documents;
insert into chunks(document_id,page_number,image_id,chunk_index,content_type,content,embedding_model,embedding)
 select document_id,1,id,0,'chart','Preços de combustíveis','teste','[1,2]' from images;
insert into storage.objects values ('antt-documents','a.pdf'),('antt-documents','b.pdf'),
 ('antt-images','A.png'),('antt-images','B.png');
set local role anon;
do $$begin
 perform 1 from documents;
 raise exception 'Leitura anônima';
exception when insufficient_privilege then null;
end$$;
set local role authenticated;
set local request.jwt.claims='{}';
do $$begin
 if exists(select from chunks) or exists(select from storage.objects)
 then raise exception 'Leitura sem autorização'; end if;
end$$;
set local request.jwt.claims='{"app_metadata":{"antt_reader":true}}';
do $$begin
 if (select count(*) from documents)<>1 or (select count(*) from images)<>1
 or (select count(*) from storage.objects)<>2 or (select count(*) from chunks)<>1
 or not exists(select from chunks where embedding_dim=2
 and search_vector @@ plainto_tsquery('portuguese','combustíveis'))
 then raise exception 'Falha de visibilidade ou indexação'; end if;
 begin
 delete from chunks;
 raise exception 'Escrita indevida';
 exception when insufficient_privilege then null;
 end;
end$$;
rollback;
