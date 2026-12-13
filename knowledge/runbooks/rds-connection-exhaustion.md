# Runbook: RDS connection exhaustion and high read latency

## Symptoms
DatabaseConnections approaches the max_connections limit for the instance class. ReadLatency and CPUUtilization
rise. Applications log "too many connections" or "remaining connection slots are reserved".

## Likely causes
- Application instances scaled out and each one opens its own connection pool (pool size × instances > max_connections).
- Connection leaks: connections are not returned to the pool after errors.
- Long-running or blocked queries hold connections open (lock contention).
- Lambda functions opening a new connection per invocation under high concurrency.

## Diagnosis
1. Query `pg_stat_activity` grouped by state, application_name and client address to see who holds connections.
2. Look for `idle in transaction` sessions and long-running queries (`now() - query_start`).
3. Check Performance Insights for top SQL and wait events (Lock, IO:DataFileRead).
4. Compare the application's instance count with its configured pool size.

## Remediation
- Terminate stuck sessions with `pg_terminate_backend(pid)` for idle-in-transaction connections.
- Put **Amazon RDS Proxy** in front of the database to pool and share connections, especially for Lambda.
- Lower the per-instance pool size and set idle timeouts in the application.
- If CPU-bound, scale up the instance class or add read replicas for read-heavy traffic.

## Prevention
Alarm on DatabaseConnections above 80% of max_connections, set `idle_in_transaction_session_timeout`, and size pools from the formula above.
