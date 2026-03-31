output "s3_bucket_name" {
  description = "S3 data landing zone bucket name"
  value       = aws_s3_bucket.data.id
}

output "s3_bucket_arn" {
  description = "S3 data bucket ARN"
  value       = aws_s3_bucket.data.arn
}

output "dynamodb_table_name" {
  description = "DynamoDB records table name"
  value       = aws_dynamodb_table.records.name
}

output "dynamodb_table_arn" {
  description = "DynamoDB records table ARN"
  value       = aws_dynamodb_table.records.arn
}

output "ingest_function_name" {
  description = "Ingest Lambda function name"
  value       = aws_lambda_function.ingest.function_name
}

output "query_function_name" {
  description = "Query Lambda function name"
  value       = aws_lambda_function.query.function_name
}

output "api_endpoint" {
  description = "API Gateway endpoint URL"
  value       = aws_apigatewayv2_api.main.api_endpoint
}

output "dashboard_url" {
  description = "CloudWatch dashboard URL"
  value       = "https://${var.aws_region}.console.aws.amazon.com/cloudwatch/home?region=${var.aws_region}#dashboards:name=${local.prefix}"
}

output "upload_command" {
  description = "Example command to upload a file and trigger the pipeline"
  value       = "aws s3 cp your-data.csv s3://${aws_s3_bucket.data.id}/incoming/your-data.csv"
}
