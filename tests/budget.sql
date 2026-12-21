begin;
set local role service_role;
do $$
begin
 assert not has_function_privilege('authenticated','public.reserve_embeddings(integer)','execute');
 for i in 1..56 loop
   assert public.reserve_embeddings(16)=16;
 end loop;
 assert public.reserve_embeddings(16)=4;
 assert public.reserve_embeddings(1)=0;
end$$;
rollback;
