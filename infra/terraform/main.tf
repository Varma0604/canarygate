terraform {
  required_providers { aws = { source = "hashicorp/aws", version = "~> 5.0" } }
}
provider "aws" { region = var.region }
variable "region" { type = string; default = "us-east-1" }
variable "project" { type = string; default = "canarygate" }

resource "aws_s3_bucket" "reports" { bucket_prefix = "${var.project}-reports-" }
resource "aws_ecr_repository" "api" { name = "${var.project}-api"; image_tag_mutability = "IMMUTABLE" }
resource "aws_ecr_repository" "dashboard" { name = "${var.project}-dashboard"; image_tag_mutability = "IMMUTABLE" }
resource "aws_ecs_cluster" "main" { name = "${var.project}-cluster" }
resource "aws_cloudwatch_log_group" "api" { name = "/ecs/${var.project}-api"; retention_in_days = 14 }
resource "aws_iam_role" "task_execution" { name = "${var.project}-execution"; assume_role_policy = jsonencode({Version="2012-10-17",Statement=[{Effect="Allow",Principal={Service="ecs-tasks.amazonaws.com"},Action="sts:AssumeRole"}]}) }
resource "aws_iam_role_policy_attachment" "execution" { role = aws_iam_role.task_execution.name; policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy" }
resource "aws_ecs_task_definition" "api" { family = "${var.project}-api"; requires_compatibilities=["FARGATE"]; network_mode="awsvpc"; cpu="256"; memory="512"; execution_role_arn=aws_iam_role.task_execution.arn; container_definitions=jsonencode([{name="api",image="${aws_ecr_repository.api.repository_url}:latest",essential=true,portMappings=[{containerPort=8000}],logConfiguration={logDriver="awslogs",options={awslogs-group=aws_cloudwatch_log_group.api.name,awslogs-region=var.region,awslogs-stream-prefix="api"}}}]) }
resource "aws_db_subnet_group" "main" { name = "${var.project}-db"; subnet_ids = data.aws_subnets.default.ids }
data "aws_vpc" "default" { default = true }
data "aws_subnets" "default" { filter { name = "vpc-id"; values = [data.aws_vpc.default.id] } }
resource "aws_security_group" "db" { name = "${var.project}-db"; vpc_id = data.aws_vpc.default.id }
resource "aws_db_instance" "postgres" {
  identifier = "${var.project}-postgres"; engine = "postgres"; engine_version = "16"; instance_class = "db.t4g.micro"
  allocated_storage = 20; db_name = "canarygate"; username = "canarygate"; manage_master_user_password = true
  db_subnet_group_name = aws_db_subnet_group.main.name; vpc_security_group_ids = [aws_security_group.db.id]
  skip_final_snapshot = true # development starter; change this in production
}
output "report_bucket" { value = aws_s3_bucket.reports.bucket }
output "api_repository" { value = aws_ecr_repository.api.repository_url }
