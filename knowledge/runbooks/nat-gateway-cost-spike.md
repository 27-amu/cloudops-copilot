# Runbook: NAT Gateway cost spike (EC2-Other)

## Symptoms
"EC2 - Other" cost jumps for one or more days. In Cost Explorer, the usage type is NatGateway-Bytes (data processing).
NAT Gateway charges per GB processed, on top of the hourly charge.

## Likely causes
- Workloads in private subnets pull large amounts of data from S3 or DynamoDB through the NAT Gateway instead of a VPC endpoint.
- Container images pulled repeatedly from public registries (ECR public, Docker Hub) by scaling nodes.
- A new data pipeline, backup job or log shipper sending data to the internet.
- Cross-AZ traffic to a NAT Gateway in another Availability Zone.

## Diagnosis
1. In Cost Explorer, group EC2-Other by Usage Type to confirm NatGateway-Bytes.
2. Enable VPC Flow Logs on the NAT Gateway's network interface and query the top destinations by bytes with Athena or Logs Insights.
3. Check whether the top destinations are S3 or DynamoDB IP ranges (published in ip-ranges.json).

## Remediation
- Add **gateway VPC endpoints** for S3 and DynamoDB (free), so that traffic bypasses the NAT Gateway.
- Add interface endpoints for ECR, CloudWatch Logs and other heavy AWS APIs, and enable an ECR pull-through cache.
- Place one NAT Gateway per AZ and route each subnet to the NAT in its own AZ.

## Prevention
Create an AWS Budgets alert or Cost Anomaly Detection monitor for EC2-Other, and include VPC endpoints in the standard VPC Terraform module.
