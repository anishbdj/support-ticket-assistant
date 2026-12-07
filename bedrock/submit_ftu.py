import boto3
import json
import base64
from dotenv import load_dotenv

load_dotenv()

form_data = {
    "companyName": "Anish Bhardwaj",
    "companyWebsite": "https://github.com/anishbdj/support-ticket-assistant",
    "intendedUsers": "No customers, just me for a personal portfolio project.",
    "industryOption": "Learning and demonstration",
    "otherIndustryOption": "",
    "useCases": "Learning and demonstration: building a support ticket assistant that answers questions from internal SOP documents and queries a tickets database, for a personal portfolio project. No customer data, no automated decisions about people."
}

client = boto3.client("bedrock", region_name="us-east-1")
client.put_use_case_for_model_access(
    formData=base64.b64encode(json.dumps(form_data).encode()).decode()
)
print("Form submitted.")