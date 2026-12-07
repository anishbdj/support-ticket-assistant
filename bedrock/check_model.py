import boto3
from dotenv import load_dotenv
load_dotenv()

client = boto3.client("bedrock", region_name="us-east-1")
r = client.get_foundation_model_availability(
    modelId="anthropic.claude-sonnet-5-5"
    )
print(r)