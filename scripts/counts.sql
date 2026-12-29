-- One line per table, then totals that must survive a restore.
SELECT format('SELECT %L || count(*) FROM %I;', tablename || ' ', tablename) FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename \gexec
SELECT 'charged ' || coalesce(sum(amount), 0) FROM charges;
SELECT 'collected ' || coalesce(sum(CASE WHEN kind IN ('refund', 'reversal') THEN -amount ELSE amount END), 0) FROM collections;
SELECT 'allocated ' || coalesce(sum(amount), 0) FROM allocations;
SELECT 'stock ' || coalesce(sum(on_hand), 0) || ' ' || coalesce(sum(reserved), 0) || ' ' || coalesce(sum(damaged), 0) || ' ' || coalesce(sum(in_transit), 0) FROM stock_balances;
SELECT 'job_states ' || md5(coalesce(string_agg(id || state || custody, ',' ORDER BY id), '')) FROM jobs;
SELECT 'files ' || count(*) || ' ' || md5(coalesce(string_agg(sha256, ',' ORDER BY id), '')) FROM attachments;
