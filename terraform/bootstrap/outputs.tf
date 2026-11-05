output "state_bucket_name" {
  description = "Goes in ../backend.hcl (gitignored)."
  value       = aws_s3_bucket.state.bucket
}
