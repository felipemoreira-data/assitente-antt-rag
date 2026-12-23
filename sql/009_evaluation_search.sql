begin;
-- O avaliador usa a chave de serviço no GitHub Actions.
grant execute on function public.search_context(text,uuid[],text,real[]) to service_role;
grant execute on function public.search_reports(text,uuid[],text,real[]) to service_role;
commit;
