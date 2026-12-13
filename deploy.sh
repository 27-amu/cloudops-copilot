#!/usr/bin/env bash
# Build, push to ECR and deploy on ECS Fargate.
# Usage: ./deploy.sh [alert-email]
set -euo pipefail
REGION="${AWS_REGION:-us-east-1}"
TAG="$(git rev-parse --short HEAD 2>/dev/null || date +%s)"
MYIP="$(curl -s https://checkip.amazonaws.com)/32"
EMAIL="${1:-}"
cd "$(dirname "$0")/infra"

terraform init -input=false
terraform apply -input=false -auto-approve -target=aws_ecr_repository.app \
  -var "region=$REGION" -var "allowed_cidr=$MYIP"
REPO="$(terraform output -raw ecr_repository_url)"

aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "${REPO%%/*}"
docker buildx build --platform linux/amd64 -t "$REPO:$TAG" --push ..

terraform apply -input=false -auto-approve -var "region=$REGION" -var "image_tag=$TAG" \
  -var "allowed_cidr=$MYIP" -var "alert_email=$EMAIL"
echo "Dashboard starts in ~1 minute. Get its IP with:"
terraform output -raw find_dashboard_ip; echo
