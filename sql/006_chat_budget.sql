begin;
create schema if not exists antt_private;
revoke all on schema antt_private from public, anon, authenticated;
create table antt_private.chat_budget (
    reader uuid primary key,
    day date not null,
    used integer not null check (used between 1 and 10)
);
revoke all on antt_private.chat_budget from public, anon, authenticated;
alter table antt_private.chat_budget enable row level security;

create function public.reserve_chat() returns boolean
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
    where b.day < excluded.day or (b.day = excluded.day and b.used < 10);
    return found;
end;
$$;
revoke all on function public.reserve_chat() from public, anon, authenticated;
grant execute on function public.reserve_chat() to authenticated;
commit;
