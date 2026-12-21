begin;
create table public.ingestion_budget (
 day date primary key,
 reserved integer not null check (reserved between 0 and 900)
);
alter table public.ingestion_budget enable row level security;
revoke all on public.ingestion_budget from public,anon,authenticated;
grant select,insert,update on public.ingestion_budget to service_role;

create function public.reserve_embeddings(amount integer) returns integer
language plpgsql security invoker set search_path='' as $$
declare
 today date := (clock_timestamp() at time zone 'America/Los_Angeles')::date;
 used integer;
begin
 if amount is null or amount not between 1 and 16 then
   raise exception 'Lote inválido';
 end if;
 insert into public.ingestion_budget values(today,0) on conflict do nothing;
 select reserved into strict used from public.ingestion_budget where day=today for update;
 update public.ingestion_budget set reserved=least(900,used+amount) where day=today;
 return least(amount,900-used);
end;
$$;
revoke all on function public.reserve_embeddings(integer) from public,anon,authenticated;
grant execute on function public.reserve_embeddings(integer) to service_role;
commit;
