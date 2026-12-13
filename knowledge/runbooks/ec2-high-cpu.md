# Runbook: EC2 / Auto Scaling group CPU saturation

## Symptoms
CPUUtilization stays above 85-90% for a sustained period. Request latency rises, and the Auto Scaling group may already be at its maximum size.

## Likely causes
- A traffic surge (marketing campaign, sale event, bot traffic) above the provisioned capacity.
- The Auto Scaling group has hit max capacity, or the scaling policy reacts too slowly.
- A CPU-heavy code path or runaway process (infinite loop, regex backtracking, heavy serialisation).
- Burstable (t3/t4g) instances that have run out of CPU credits (check CPUCreditBalance).

## Diagnosis
1. Compare RequestCount with CPUUtilization. If requests rose too, it is load. If requests are flat, it is the code or a process.
2. Check the Auto Scaling group activity history for failed or capped scale-outs.
3. For burstable instances, check CPUCreditBalance and CPUSurplusCreditsCharged.
4. Profile a hot instance (top, py-spy, async-profiler) through SSM Session Manager.

## Remediation
- Temporarily raise the Auto Scaling group's max capacity and desired count.
- Switch to a target-tracking policy on average CPU at 50-60%, or on ALBRequestCountPerTarget.
- Block abusive traffic with AWS WAF rate-based rules if the surge comes from bots.
- Move burstable instances to unlimited mode or to a fixed-performance instance family.

## Prevention
Load-test before major events, use predictive scaling for daily patterns, and alarm on sustained CPU above 80%.
