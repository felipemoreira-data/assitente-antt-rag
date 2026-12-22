begin;
alter table antt_private.chat_budget
    drop constraint chat_budget_used_check,
    add constraint chat_budget_used_check check (used between 1 and 50);

create or replace function public.reserve_chat() returns boolean
language plpgsql security definer set search_path = '' as $$
declare
    who uuid := auth.uid();
    today date := (statement_timestamp() at time zone 'America/Sao_Paulo')::date;
begin
    if who is null or (auth.jwt()->'app_metadata'->'antt_reader') is distinct from 'true'::jsonb then
        return false;
    end if;
    insert into antt_private.chat_budget as b (reader, day, used)
    values (who, today, 1)
    on conflict (reader) do update
    set day = excluded.day,
        used = case when b.day < excluded.day then 1 else b.used + 1 end
    where b.day < excluded.day or (b.day = excluded.day and b.used < 50);
    return found;
end;
$$;
revoke all on function public.reserve_chat() from public, anon, authenticated;
grant execute on function public.reserve_chat() to authenticated;

create function public.chat_remaining() returns integer
language sql stable security definer set search_path = '' as $$
    select case when auth.uid() is not null
        and auth.jwt()->'app_metadata'->'antt_reader' = 'true'::jsonb
        then 50 - coalesce((
            select used from antt_private.chat_budget
            where reader = auth.uid()
              and day = (statement_timestamp() at time zone 'America/Sao_Paulo')::date
        ), 0)
    end
$$;
revoke all on function public.chat_remaining() from public, anon, authenticated;
grant execute on function public.chat_remaining() to authenticated;
commit;
