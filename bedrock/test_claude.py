import boto3
from dotenv import load_dotenv

load_dotenv()  # reads the keys from .env

client = boto3.client("bedrock-runtime", region_name="ap-southeast-2")

response = client.converse(
    modelId="au.anthropic.claude-sonnet-4-6",
    messages=[{"role": "user", "content": [{"text": "Say hello in one short sentence."}]}],
)

print(response["output"]["message"]["content"][0]["text"])