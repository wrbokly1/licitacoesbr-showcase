#!/usr/bin/env bash
# Deploys the daily PNCP snapshot stack. Run it from AWS CloudShell, which already has the console
# session's credentials and the SAM CLI, so no access keys are created or stored.
#   git clone https://github.com/wrbokly1/licitacoesbr-showcase && cd licitacoesbr-showcase && bash aws/deploy.sh
set -euo pipefail
cd "$(dirname "$0")"

cp ../rag/fetch_corpus.py function/   # single source for the download logic
sam validate --lint
sam build
sam deploy --stack-name pncp-snapshot --resolve-s3 --capabilities CAPABILITY_IAM \
  --no-confirm-changeset --no-fail-on-empty-changeset

FUNCTION=$(aws cloudformation describe-stacks --stack-name pncp-snapshot \
  --query "Stacks[0].Outputs[?OutputKey=='Function'].OutputValue" --output text)
aws lambda invoke --function-name "$FUNCTION" --payload '{}' --cli-binary-format raw-in-base64-out /tmp/out.json
cat /tmp/out.json; echo
