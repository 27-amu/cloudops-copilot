# Runbook: Gradual database slowdown (slow queries / missing index)

## Symptoms
Several database metrics are moderately elevated at the same time for hours: CPU up by 5-15 points,
connections up by 10-20%, read latency up 20-50%. None of them crosses a static alarm threshold.
This "slow burn" pattern often follows a schema migration or a new query.

## Likely causes
- A migration dropped or failed to create an index, so a frequent query now does a sequential scan.
- Table bloat or outdated statistics after a large data load (autovacuum or ANALYZE has not run).
- A new feature introduced an N+1 query pattern.

## Diagnosis
1. Use Performance Insights or `pg_stat_statements` and sort by total_exec_time to find the most expensive queries since the change.
2. Run `EXPLAIN (ANALYZE, BUFFERS)` on the top query and look for Seq Scan on large tables.
3. Check `pg_stat_user_tables` for n_dead_tup and last_autoanalyze.
4. Correlate the start time with the migration or deploy log.

## Remediation
- Create the missing index with `CREATE INDEX CONCURRENTLY` to avoid locking the table.
- Run `ANALYZE` on affected tables, and `VACUUM` where bloat is high.
- Fix N+1 patterns with joins or batched loading.

## Prevention
Review migrations for index changes, run EXPLAIN on new queries in CI, and use multivariate or anomaly-based alarms instead of only static thresholds.
