output "bucket"      { value = aws_s3_bucket.landing.bucket }
output "lambda_name" { value = aws_lambda_function.validator.function_name }
output "log_group"   { value = aws_cloudwatch_log_group.validator.name }
output "alarm_name"  { value = aws_cloudwatch_metric_alarm.validator_errors.alarm_name }
