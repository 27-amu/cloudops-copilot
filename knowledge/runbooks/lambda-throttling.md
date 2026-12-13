# Runbook: AWS Lambda throttling

## Symptoms
The Throttles metric rises above zero, often with longer Duration and growing queue depth (SQS ApproximateAgeOfOldestMessage)
or 429 TooManyRequestsException errors for synchronous callers.

## Likely causes
- The account's regional concurrency limit is reached (default 1,000, lower on new accounts).
- Reserved concurrency on the function is set too low for current traffic.
- Duration increased (a slow dependency), so each invocation holds concurrency longer: concurrency ≈ requests/s × duration.
- A burst of events (S3 batch upload, SQS backlog) exceeds the scaling rate.

## Diagnosis
1. Check ConcurrentExecutions against the account limit (Service Quotas) and the function's reserved concurrency.
2. Check whether Duration rose at the same time. If so, find the slow dependency in X-Ray traces.
3. Identify the event source and whether the burst is expected.

## Remediation
- Raise reserved concurrency for the function, or request a higher account concurrency quota.
- Reduce duration: add timeouts on downstream calls, raise memory (which also adds CPU), and reuse connections.
- For SQS sources, set a maximum concurrency on the event source mapping so the function scales smoothly.
- Retry throttled synchronous calls on the client side with exponential backoff and jitter.

## Prevention
Alarm on Throttles > 0 and on ConcurrentExecutions above 80% of the limit. Use provisioned concurrency for latency-critical functions.
