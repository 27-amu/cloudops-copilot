# Runbook: ALB target 5xx errors and high latency

## Symptoms
HTTPCode_Target_5XX_Count and TargetResponseTime (p95) on the Application Load Balancer rise together.
Error rate goes above 1% and the p95 latency doubles. This often starts within minutes of a deployment.

## Likely causes
- A bad application release: an unhandled exception, a slow new code path or a misconfigured feature flag.
- A downstream dependency (database, cache, third-party API) that is slow or failing, so requests time out.
- Unhealthy targets: instances failing health checks leave fewer healthy targets to carry the load.

## Diagnosis
1. Compare the incident start time with the deployment history (CodeDeploy, GitHub Actions, ECS service events).
2. In CloudWatch Logs Insights, filter application logs for `level = "ERROR"` and group by exception type.
3. Check the target group's HealthyHostCount and UnHealthyHostCount metrics.
4. Check whether the downstream database shows rising latency or connections at the same time.

## Remediation
- If it started with a deployment, roll back to the previous version first and investigate afterwards.
- If targets are unhealthy, replace them, or scale out the Auto Scaling group to restore capacity.
- If a dependency is slow, enable circuit breakers or timeouts and serve degraded responses.

## Prevention
Use canary or blue/green deployments with automatic rollback on a CloudWatch alarm for 5xx rate and p95 latency.
