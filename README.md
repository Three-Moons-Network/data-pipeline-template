# Data Pipeline Template

Production-ready serverless data pipeline on AWS. Drop a CSV or JSON file into S3, and it automatically ingests, normalizes, and stores the records in DynamoDB — with a query API and CloudWatch dashboard included.

Built as a reference implementation by [Three Moons Network](https://threemoonsnetwork.net) — an AI consulting practice helping small businesses automate with production-grade systems.

## Architecture

```
                    ┌──────────────────────────────────────────────────────────┐
                    │                       AWS Cloud                          │
                    │                                                          │
  Upload file ──▶   │  S3 Bucket ──(event)──▶ Ingest Lambda ──▶ DynamoDB      │
  (CSV/JSON)        │  incoming/              parse + enrich    records table  │
                    │                              │                  │        │
                    │                              ▼                  │        │
                    │                         CloudWatch              │        │
                    │                         Logs + Alarms           │        │
                    │                                                 │        │
  GET /records ──▶  │  API Gateway ──▶ Query Lambda ─────────────────┘        │
  GET /stats        │  (HTTP API)      read-only access                       │
                    │       │                                                  │
                    │       ▼                                                  │
                    │  CloudWatch Dashboard                                    │
                    │  (invocations, errors, latency, DynamoDB capacity)       │
                    └──────────────────────────────────────────────────────────┘
```

## How It Works

1. **Upload** a CSV, JSON, or JSONL file to `s3://bucket/incoming/`
2. **S3 event** triggers the Ingest Lambda automatically
3. **Ingest Lambda** parses the file, generates deterministic record IDs (idempotent), enriches each row with metadata, and batch-writes to DynamoDB
4. **Query API** provides read access to the records via API Gateway

### Supported File Formats

| Format | Detection | Notes |
|--------|-----------|-------|
| CSV | `.csv` extension | Auto-detects delimiter (comma, semicolon, tab, pipe) |
| TSV | `.tsv` extension | Tab-delimited, handled by CSV parser |
| JSON | `.json` extension | Array of objects |
| JSONL | `.jsonl` extension | Newline-delimited JSON |

### API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/records` | List records (supports `?source=`, `?status=`, `?limit=`) |
| `GET` | `/records/{record_id}` | Get a single record by ID |
| `GET` | `/stats` | Aggregated counts by status |

### Example: End to End

```bash
# Upload a CSV
aws s3 cp customers.csv s3://data-pipeline-dev-data-123456789/incoming/customers.csv

# Check stats (give it a few seconds for Lambda to process)
curl https://your-api-id.execute-api.us-east-1.amazonaws.com/stats

# Query records
curl "https://your-api-id.execute-api.us-east-1.amazonaws.com/records?limit=10"

# Get a specific record
curl https://your-api-id.execute-api.us-east-1.amazonaws.com/records/abc123def456
```

## Quick Start

### Prerequisites

- AWS account with CLI configured
- Terraform >= 1.5
- Python 3.11+

### 1. Clone and configure

```bash
git clone git@github.com:Three-Moons-Network/data-pipeline-template.git
cd data-pipeline-template
cp terraform/terraform.tfvars.example terraform/terraform.tfvars
# Edit terraform.tfvars if you want to change defaults
```

### 2. Build Lambda packages

```bash
./scripts/deploy.sh
```

### 3. Deploy

```bash
cd terraform
terraform init
terraform plan -out=tfplan
terraform apply tfplan
```

### 4. Test it

```bash
# Terraform outputs the upload command
BUCKET=$(terraform output -raw s3_bucket_name)
API=$(terraform output -raw api_endpoint)

# Create a test file
echo "name,email,amount" > /tmp/test.csv
echo "Alice,alice@example.com,100" >> /tmp/test.csv
echo "Bob,bob@example.com,250" >> /tmp/test.csv

# Upload
aws s3 cp /tmp/test.csv "s3://$BUCKET/incoming/test.csv"

# Wait a moment, then check
sleep 3
curl "$API/stats"
```

### 5. Tear down

```bash
# Empty the S3 bucket first (required before Terraform can destroy it)
aws s3 rm "s3://$BUCKET" --recursive
terraform destroy
```

## Project Structure

```
├── src/
│   ├── ingest.py             # S3-triggered: parse, enrich, write to DynamoDB
│   └── query.py              # API Gateway: read from DynamoDB
├── tests/
│   ├── test_ingest.py        # Ingest tests with moto (mocked S3 + DynamoDB)
│   └── test_query.py         # Query tests with moto
├── terraform/
│   ├── main.tf               # All infra: S3, DynamoDB, Lambdas, API GW, CW
│   ├── outputs.tf            # Bucket name, table name, API URL, dashboard URL
│   ├── backend.tf            # Remote state (commented for local use)
│   └── terraform.tfvars.example
├── scripts/
│   └── deploy.sh             # Build both Lambda zip packages
├── .github/workflows/
│   └── ci.yml                # Test, lint, TF validate, package
├── requirements.txt          # Runtime: boto3
└── requirements-dev.txt      # Dev: pytest, ruff, moto
```

## Infrastructure Details

| Resource | Purpose |
|----------|---------|
| S3 Bucket | Data landing zone with versioning, encryption, lifecycle (IA after 30d) |
| DynamoDB (on-demand) | Record store with point-in-time recovery |
| Lambda — Ingest | Parses files, 256MB / 60s, triggered by S3 events on `incoming/` |
| Lambda — Query | Read API, 128MB / 10s, triggered by API Gateway |
| API Gateway HTTP API | GET endpoints with CORS, throttling (10 req/s) |
| CloudWatch Log Groups | Lambda + API Gateway logs, 14-day retention |
| CloudWatch Alarms | Ingest errors > 3 in 5min, DynamoDB write throttles |
| CloudWatch Dashboard | 4-panel: invocations/errors, duration, DynamoDB capacity, query latency |

## Design Decisions

**Why DynamoDB over RDS?** For this pattern (high write throughput from batch ingestion, simple key-value reads), DynamoDB on-demand is cheaper and requires zero capacity planning. If you need complex queries or joins, swap in Aurora Serverless.

**Why deterministic record IDs?** The `record_id` is a hash of the source key + row content. This means re-uploading the same file is idempotent — it overwrites the same records rather than creating duplicates.

**Why two separate Lambdas?** Ingest and query have different IAM needs (write vs. read), different timeout profiles (60s vs. 10s), and different scaling patterns. Separating them follows least-privilege and keeps blast radius small.

## CI/CD

GitHub Actions on push/PR to `main`:

- **Test** — `pytest` with moto-mocked AWS services
- **Lint** — `ruff format --check` + `ruff check`
- **Terraform Validate** — `fmt -check`, `init -backend=false`, `validate`
- **Package** — Builds `ingest.zip` + `query.zip` artifacts on main merges

## Cost Estimate

For moderate usage (< 100 files/day, < 1M records/month):

| Component | Estimated Monthly Cost |
|-----------|----------------------|
| Lambda | ~$0 (free tier) |
| API Gateway | ~$0 (free tier) |
| DynamoDB (on-demand) | ~$1-5 (depends on record count) |
| S3 | ~$0.50 (storage + requests) |
| CloudWatch | ~$0.50 (logs + dashboard) |

**Total: ~$2-6/month.** Scales linearly — no reserved capacity needed.

## Customization

**Add a processing step:** Create a `src/processor.py` Lambda triggered by DynamoDB Streams to transform records after ingestion (e.g., AI enrichment, aggregation, notifications).

**Change the file trigger path:** Edit `filter_prefix` in `aws_s3_bucket_notification` in `main.tf`.

**Add authentication:** Add a Lambda authorizer or API key to the API Gateway routes.

**Switch to provisioned DynamoDB:** Set `dynamodb_billing_mode = "PROVISIONED"` and add `read_capacity` / `write_capacity` variables.

## License

MIT

## Author

Charles Harvey ([linuxlsr](https://github.com/linuxlsr)) — [Three Moons Network LLC](https://threemoonsnetwork.net)
