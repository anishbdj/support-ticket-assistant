#!/usr/bin/env bash
# create_infrastructure.sh — Support Ticket Intelligence Assistant (Foundry port)
#
# WHAT THIS IS
#   The script version of everything just created by clicking in the
#   Foundry / Azure portals on 2026-12-08:
#     1. Foundry resource  support-ticket-assistan-resource  (East US 2)
#     2. Foundry project   support-ticket-assistant
#     3. Model deployment  gpt-4.1-mini, version 2025-04-14, Global Standard
#     4. Azure AI Search   support-ticket-search, Free tier ($0)
#   It exists so the setup is repeatable and in Git for the production
#   phase — the same resources, the same names, no clicking.
#
# DO NOT RUN THIS NOW.
#   Those resources already exist. Running it again would fail
#   (resource / custom-domain already in use, and only ONE Free-tier
#   search service is allowed per subscription).
#   Run it only to rebuild from scratch (new subscription / new
#   environment), after deleting the old resources first.
#
# COST — a script does NOT make it free. The cost is the resource,
# not the way you create it:
#   - Creating the resource, project and deployment: $0
#   - Azure AI Search, Free tier: $0 (50 MB, 3 indexes, 1 per subscription)
#   - Calling gpt-4.1-mini: pay-per-token, a few cents for our test
#     questions — on pay-as-you-go, because the $200 credit was never
#     allocated (support request 2612080040005062, still open).
#   - The starter project anishbdj-2290 (auto-created by the portal)
#     is NOT touched by this script. It costs $0 sitting unused.
#     Delete it separately, only after the new project works.
#
# PREREQUISITES
#   - Azure CLI 2.80.0 or later (the `project create` command was added
#     in 2.80.0 — earlier versions fail with "unrecognized arguments").
#     Check with:  az version
#   - Signed in:  az login
#   - Owner / Contributor on the resource group.
#
# HOW THE UI STEPS MAP TO THE SCRIPT (so you can see what each click did)
#   ai.azure.com -> Create new project
#       = az cognitiveservices account create (the Foundry resource)
#         + az cognitiveservices account project create (the project)
#       The portal toggle "Set up recommended resources" OFF
#       = we simply do NOT create an App Insights resource.
#   Deploy a base model -> gpt-4.1-mini -> Default settings
#       = az cognitiveservices account deployment create, below.
#       gpt-4o-mini was skipped on purpose: Foundry marks it
#       "Deprecated — retiring 13 Apr 2027".
#   portal.azure.com -> Create a resource -> Foundry IQ (Azure AI Search)
#       -> Pricing tier Free
#       = az search service create --sku free, below.
#   The search INDEX itself (insurance-sops) is NOT created here —
#   foundry/create_search_index.py creates it and uploads the SOPs.
#   Keys are NEVER printed by this script. The optional block at the
#   end writes them straight into .env (git-ignored), never to chat.

set -euo pipefail

# ---- Names — exactly the ones created in the portal on 2026-12-08 ----
RESOURCE_GROUP="rg-anishbdj-2266"
LOCATION="eastus2"                       # East US 2, chosen in the portal
FOUNDRY_RESOURCE="support-ticket-assistan-resource"  # note: portal spelling, no "t" in "assistan"
PROJECT_NAME="support-ticket-assistant"
MODEL_NAME="gpt-4.1-mini"
MODEL_VERSION="2025-04-14"              # version shown on the model page
DEPLOYMENT_NAME="gpt-4.1-mini"          # deployment name = model name here
SKU_CAPACITY_TPM=10                     # 10 = 10k tokens/min rate limit, NOT a charge.
                                        # Pay-per-token still applies; raise only if throttled.
SEARCH_SERVICE="support-ticket-search"
SEARCH_INDEX="insurance-sops"           # created later by create_search_index.py

echo "Subscription in use:"
az account show --query "{name:name, id:id}" -o table

# ---- 1. Resource group (already exists — this is a no-op if it does) ----
echo "--- 1. Resource group $RESOURCE_GROUP ($LOCATION)"
az group create --name "$RESOURCE_GROUP" --location "$LOCATION" -o none

# ---- 2. Foundry resource ----
# --kind AIServices + --allow-project-management true is what makes this
# a Foundry resource that can host projects. That flag CANNOT be changed
# after creation — leave it out and the resource can never host a project.
# --assign-identity creates the managed identity project creation needs.
# --custom-domain must be globally unique.
echo "--- 2. Foundry resource $FOUNDRY_RESOURCE"
az cognitiveservices account create \
  --name "$FOUNDRY_RESOURCE" \
  --resource-group "$RESOURCE_GROUP" \
  --kind AIServices \
  --sku S0 \
  --location "$LOCATION" \
  --custom-domain "$FOUNDRY_RESOURCE" \
  --assign-identity \
  --allow-project-management true

# ---- 3. Foundry project ----
echo "--- 3. Foundry project $PROJECT_NAME"
az cognitiveservices account project create \
  --name "$FOUNDRY_RESOURCE" \
  --resource-group "$RESOURCE_GROUP" \
  --project-name "$PROJECT_NAME" \
  --location "$LOCATION"

# ---- 4. Model deployment: gpt-4.1-mini, Global Standard ----
echo "--- 4. Deployment $DEPLOYMENT_NAME ($MODEL_NAME $MODEL_VERSION, GlobalStandard)"
az cognitiveservices account deployment create \
  --name "$FOUNDRY_RESOURCE" \
  --resource-group "$RESOURCE_GROUP" \
  --deployment-name "$DEPLOYMENT_NAME" \
  --model-name "$MODEL_NAME" \
  --model-version "$MODEL_VERSION" \
  --model-format OpenAI \
  --sku-name GlobalStandard \
  --sku-capacity "$SKU_CAPACITY_TPM"

echo "--- Deployment state:"
az cognitiveservices account deployment show \
  --name "$FOUNDRY_RESOURCE" --resource-group "$RESOURCE_GROUP" \
  --deployment-name "$DEPLOYMENT_NAME" \
  --query "properties.provisioningState" -o tsv

# ---- 5. Azure AI Search, Free tier ----
# Only ONE Free service per subscription. A second create fails —
# that is expected, not an error in this script.
echo "--- 5. Azure AI Search $SEARCH_SERVICE (Free tier)"
az search service create \
  --name "$SEARCH_SERVICE" \
  --resource-group "$RESOURCE_GROUP" \
  --sku free \
  --location "$LOCATION"

# ---- 6. Keys -> .env (OPTIONAL, off by default) ----
# Uncomment the block below to write the keys straight into .env.
# It never prints a key: values go from the CLI into the file only,
# and a line is added only if it is not already there.
#   FOUNDRY_ENDPOINT="https://${FOUNDRY_RESOURCE}.openai.azure.com/"
#   FOUNDRY_KEY="$(az cognitiveservices account keys list \
#     --name "$FOUNDRY_RESOURCE" --resource-group "$RESOURCE_GROUP" \
#     --query key1 -o tsv)"
#   SEARCH_ENDPOINT="https://${SEARCH_SERVICE}.search.windows.net"
#   SEARCH_KEY="$(az search admin-key show \
#     --service-name "$SEARCH_SERVICE" --resource-group "$RESOURCE_GROUP" \
#     --query primaryKey -o tsv)"
#   for line in \
#     "AZURE_OPENAI_ENDPOINT=${FOUNDRY_ENDPOINT}" \
#     "AZURE_OPENAI_API_KEY=${FOUNDRY_KEY}" \
#     "AZURE_OPENAI_CHAT_DEPLOYMENT=${DEPLOYMENT_NAME}" \
#     "AZURE_SEARCH_ENDPOINT=${SEARCH_ENDPOINT}" \
#     "AZURE_SEARCH_API_KEY=${SEARCH_KEY}" \
#     "AZURE_SEARCH_INDEX=${SEARCH_INDEX}"; do
#     key="${line%%=*}"
#     grep -q "^${key}=" .env 2>/dev/null || printf '%s\n' "$line" >> .env
#   done
#   echo ".env updated (keys not shown). Verify with: grep -c AZURE .env"

echo "--- Done. Next: run foundry/create_search_index.py to create the"
echo "    '$SEARCH_INDEX' index, then python foundry/agent.py to test."
echo "    Remember: model calls cost a few cents on pay-as-you-go until"
echo "    the \$200 credit (support request 2612080040005062) is resolved."
