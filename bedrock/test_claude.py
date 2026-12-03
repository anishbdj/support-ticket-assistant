import boto3
from dotenv import load_dotenv

load_dotenv()  # reads the keys from .env

client = boto3.client("bedrock-runtime", region_name="us-east-1")

response = client.converse(
    modelId="us.anthropic.claude-sonnet-5-5",
    messages=[{"role": "user", "content": [{"text": "Say hello in one short sentence."}]}],
)

print(response["output"]["message"]["content"][0]["text"])