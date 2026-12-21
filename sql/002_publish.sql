begin;
create function public.publish_text(target uuid, expected integer)
returns void language plpgsql security invoker set search_path = '' as $$
declare
    url text;
    pages integer;
begin
    select source_url,total_pages into strict url,pages from public.documents
        where id=target and status='pending' for update;
    if expected is null or expected < 1 or not (
        select count(*)=expected and count(distinct (embedding_model,embedding_dim))=1
            and max(page_number)<=pages
        from public.chunks where document_id=target and content_type in ('text','table')
    ) then
        raise exception 'Índice incompleto ou incompatível';
    end if;
    update public.documents set status='archived' where source_url=url and status='ready';
    update public.documents set status='ready' where id=target;
end;
$$;
revoke all on function public.publish_text(uuid,integer) from public,anon,authenticated;
grant execute on function public.publish_text(uuid,integer) to service_role;
commit;
