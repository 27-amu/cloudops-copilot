output "ecr_repository_url" {
  value = aws_ecr_repository.app.repository_url
}

output "cluster" {
  value = aws_ecs_cluster.main.name
}

output "sns_topic_arn" {
  value = aws_sns_topic.alerts.arn
}

output "find_dashboard_ip" {
  description = "Fargate assigns the public IP at start-up. This command prints it."
  value       = "aws ecs list-tasks --cluster ${aws_ecs_cluster.main.name} --service-name dashboard --query 'taskArns[0]' --output text | xargs -I{} aws ecs describe-tasks --cluster ${aws_ecs_cluster.main.name} --tasks {} --query \"tasks[0].attachments[0].details[?name=='networkInterfaceId'].value\" --output text | xargs -I{} aws ec2 describe-network-interfaces --network-interface-ids {} --query 'NetworkInterfaces[0].Association.PublicIp' --output text"
}
