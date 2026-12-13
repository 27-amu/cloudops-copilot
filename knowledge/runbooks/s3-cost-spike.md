# Runbook: Amazon S3 cost spike

## Symptoms
Amazon S3 cost jumps for a day or more. In Cost Explorer, the usage type shows Requests-Tier1 (PUT/LIST), Requests-Tier2 (GET),
DataTransfer-Out-Bytes or TimedStorage growth.

## Likely causes
- A job that LISTs or GETs millions of small objects (a misconfigured sync, crawler or analytics scan).
- A request loop: a Lambda triggered by S3 writes back to the same bucket and prefix, triggering itself recursively.
- Public or hot-linked objects served directly from S3 to the internet (data transfer out).
- Versioning enabled with frequent overwrites and no lifecycle rule on non-current versions.

## Diagnosis
1. Group S3 cost by Usage Type and by bucket (enable cost allocation tags or S3 Storage Lens).
2. Use S3 server access logs or CloudTrail data events to find the top requesters and operations.
3. Check bucket event notifications for a Lambda that writes back to the same bucket.

## Remediation
- Stop or fix the runaway job, and break recursive triggers by writing to a different prefix or bucket.
- Serve public content through CloudFront instead of directly from S3.
- Add lifecycle rules to expire non-current versions and move cold data to Intelligent-Tiering or Glacier.

## Prevention
Turn on AWS Cost Anomaly Detection, tag buckets by team, and review S3 Storage Lens dashboards monthly.
