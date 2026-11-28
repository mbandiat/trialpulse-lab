# TrialPulse Lab

A small healthcare data platform built to practice cloud operations on AWS.
Synthetic clinical trial enrollment data flows from landing files to a customer API,
with validation, monitoring and quality gates at each stage. No real patient data is used.

## Architecture

```
Site CSV files -> S3 (encrypted, versioned) -> Lambda validation -> CloudWatch alarm -> SNS email
       -> Pipeline: bronze -> silver (MERGE) -> gold -> quality gate
       -> PostgreSQL (staging table swap) -> FastAPI with JWT auth -> customer
```

## What is in the repo

| Folder | Contents |
| --- | --- |
| `terraform/` | S3 bucket, validation Lambda, IAM role, CloudWatch log group and alarm, SNS email (13 resources) |
| `lambda/` | File validator: schema, size and empty file checks |
| `scripts/` | Synthetic data generator, local pipeline, serving loader, test token tool |
| `api/` | FastAPI service with JWT validation and request ID logging |

## Run it

```bash
# Infrastructure (us-east-2)
cd terraform && terraform init && terraform plan -out=tfplan && terraform apply tfplan && cd ..

# Data and pipeline
python scripts/generate_data.py
python scripts/run_pipeline_local.py --reset

# Serving and API
docker run -d --name tp-pg -e POSTGRES_PASSWORD=lab -p 5432:5432 postgres:16
python scripts/load_serving.py
uvicorn api.app:app --port 8000
```

## Failure drills

| Drill | How it was triggered | What caught it |
| --- | --- | --- |
| Schema change | Uploaded a file with `trial_arm` renamed to `arm` | Lambda rejected it, CloudWatch alarm emailed |
| Duplicate load | Rerun with INSERT instead of MERGE | Quality gate found 1,595 duplicate keys and blocked the gold export |
| Expired token | Token with a 5 second lifetime | API returned 401 `token_expired` |
| Wrong scope | Token without `enrollment:read` | API returned 403 |
| Database down | Stopped the Postgres container | API returned 503, recovered after restart |

## Notes

* Synthetic data only. Logs record file names, sizes and request IDs, never record contents.
* Lab secrets (local database password, test token secret) are for local use only.
* `terraform.tfvars`, state files and generated data are excluded from Git.
