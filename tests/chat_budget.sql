-- Banco descartável com mock_supabase.sql e migração 006.
begin;
create or replace function auth.uid() returns uuid language sql stable
as $$ select (auth.jwt()->>'sub')::uuid $$;
do $$ begin
    assert not has_function_privilege('anon','public.reserve_chat()','execute');
    assert not has_table_privilege('authenticated','antt_private.chat_budget','update');
end $$;
set local role authenticated;
set local request.jwt.claims = '{"sub":"00000000-0000-0000-0000-000000000001","user_metadata":{"antt_reader":true}}';
do $$ begin assert not public.reserve_chat(); end $$;
set local request.jwt.claims = '{"sub":"00000000-0000-0000-0000-000000000001","app_metadata":{"antt_reader":true}}';
do $$ begin
    for i in 1..10 loop assert public.reserve_chat(); end loop;
    assert not public.reserve_chat();
end $$;
set local request.jwt.claims = '{"sub":"00000000-0000-0000-0000-000000000002","app_metadata":{"antt_reader":true}}';
do $$ begin assert public.reserve_chat(); end $$;
reset role;
update antt_private.chat_budget set day = day - 1 where used = 10;
set local role authenticated;
set local request.jwt.claims = '{"sub":"00000000-0000-0000-0000-000000000001","app_metadata":{"antt_reader":true}}';
do $$ begin assert public.reserve_chat(); end $$;
reset role;
do $$ begin assert (select sum(used)=2 from antt_private.chat_budget); end $$;
rollback;
