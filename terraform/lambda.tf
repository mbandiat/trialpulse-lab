resource "aws_cloudwatch_log_group" "validator" {
  name              = "/aws/lambda/trialpulse-validator"
  retention_in_days = 7
}

resource "aws_iam_role" "validator" {
  name = "trialpulse-validator-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "validator" {
  name = "read-landing-write-logs"
  role = aws_iam_role.validator.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.landing.arn}/*"
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.validator.arn}:*"
      }
    ]
  })
}

data "archive_file" "validator" {
  type        = "zip"
  source_file = "${path.module}/../lambda/validator.py"
  output_path = "${path.module}/validator.zip"
}

resource "aws_lambda_function" "validator" {
  function_name    = "trialpulse-validator"
  role             = aws_iam_role.validator.arn
  handler          = "validator.handler"
  runtime          = "python3.12"
  timeout          = 30
  memory_size      = 128
  filename         = data.archive_file.validator.output_path
  source_code_hash = data.archive_file.validator.output_base64sha256
  depends_on       = [aws_cloudwatch_log_group.validator]
}

resource "aws_lambda_permission" "allow_s3" {
  statement_id  = "AllowS3Invoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.validator.function_name
  principal     = "s3.amazonaws.com"
  source_arn    = aws_s3_bucket.landing.arn
}

resource "aws_s3_bucket_notification" "landing" {
  bucket = aws_s3_bucket.landing.id
  lambda_function {
    lambda_function_arn = aws_lambda_function.validator.arn
    events              = ["s3:ObjectCreated:*"]
    filter_suffix       = ".csv"
  }
  depends_on = [aws_lambda_permission.allow_s3]
}
