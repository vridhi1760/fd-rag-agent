-- Close the original tables to Supabase's public (anon) key. The scraper and
-- backend use the service key, which bypasses row level security.
-- Safe to run more than once.
alter table banks        enable row level security;
alter table fd_rates     enable row level security;
alter table tc_documents enable row level security;
alter table tc_chunks    enable row level security;
