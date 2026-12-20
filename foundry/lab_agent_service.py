import argparse
import json
import os
import re

from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import FunctionTool, PromptAgentDefinition
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv
from openai.types.responses.response_input_item_param import FunctionCallOutput

AGENT_NAME = "lab-support-agent"

TICKET_STATUSES = {
    "T-1042": {"status": "In Progress", "priority": "High"},
    "T-2048": {"status": "Resolved", "priority": "Low"},
}


def get_ticket_status(ticket_id: str) -> dict[str, str]:
    """Return fake local status data for a known support ticket."""
    try:
        return {"ticket_id": ticket_id, **TICKET_STATUSES[ticket_id]}
    except KeyError:
        raise ValueError(f"No status is available for ticket {ticket_id!r}") from None


def publish_agent(project: AIProjectClient) -> None:
    model_deployment = os.getenv("FOUNDRY_MODEL_DEPLOYMENT")
    if not model_deployment:
        raise RuntimeError("FOUNDRY_MODEL_DEPLOYMENT is not set")

    ticket_status_tool = FunctionTool(
        name="get_ticket_status",
        description=(
            "Look up the current status and priority for a support ticket "
            "using its exact ticket ID."
        ),
        parameters={
            "type": "object",
            "properties": {"ticket_id": {"type": "string"}},
            "required": ["ticket_id"],
            "additionalProperties": False,
        },
        strict=True,
    )

    agent = project.agents.create_version(
        agent_name=AGENT_NAME,
        definition=PromptAgentDefinition(
            model=model_deployment,
            instructions=(
                "You are a support assistant. Answer only from the tools and "
                "documents provided to you. If the provided information does "
                "not contain the answer, clearly say that you do not know."
            ),
            tools=[ticket_status_tool],
        ),
    )

    print(f"Agent name: {agent.name}")
    print(f"Agent version: {agent.version}")


def run_existing_agent(project: AIProjectClient) -> None:
    client = project.get_openai_client(agent_name=AGENT_NAME)
    conversation = client.conversations.create()

    def finish_response(response):
        while True:
            function_calls = [
                item for item in response.output if item.type == "function_call"
            ]
            if not function_calls:
                return response

            function_outputs = []
            for function_call in function_calls:
                if function_call.name != "get_ticket_status":
                    raise RuntimeError(
                        f"Unexpected function call: {function_call.name}"
                    )

                arguments = json.loads(function_call.arguments)
                if not isinstance(arguments, dict) or set(arguments) != {"ticket_id"}:
                    raise ValueError("Function arguments must contain only ticket_id")
                ticket_id = arguments["ticket_id"]
                if (
                    not isinstance(ticket_id, str)
                    or re.fullmatch(r"T-\d{4}", ticket_id) is None
                ):
                    raise ValueError("ticket_id must match the format T-1234")
                if (
                    not isinstance(function_call.call_id, str)
                    or not function_call.call_id
                ):
                    raise RuntimeError("Function call did not include a call_id")

                local_result = get_ticket_status(ticket_id)
                function_outputs.append(
                    FunctionCallOutput(
                        type="function_call_output",
                        call_id=function_call.call_id,
                        output=json.dumps(local_result),
                    )
                )

            response = client.responses.create(
                conversation=conversation.id,
                input=function_outputs,
            )

    first_response = finish_response(
        client.responses.create(
            conversation=conversation.id,
            input="My ticket reference is T-1042 and the issue is a leaking pipe",
        )
    )
    print("First response:")
    print(first_response.output_text)

    second_response = finish_response(
        client.responses.create(
            conversation=conversation.id,
            input="What was my ticket reference and issue?",
        )
    )
    print("Second response:")
    print(second_response.output_text)

    status_response = finish_response(
        client.responses.create(
            conversation=conversation.id,
            input="What is the status of ticket T-1042?",
        )
    )
    print("Ticket status answer:")
    print(status_response.output_text)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Create a new agent version instead of using the existing agent",
    )
    args = parser.parse_args()

    # Load lab configuration from the workspace's .env file.
    load_dotenv()

    project_endpoint = os.getenv("FOUNDRY_PROJECT_ENDPOINT")
    if not project_endpoint:
        raise RuntimeError("FOUNDRY_PROJECT_ENDPOINT is not set")

    # Use Microsoft Entra authentication for the Foundry project.
    project = AIProjectClient(
        endpoint=project_endpoint,
        credential=DefaultAzureCredential(),
    )

    if args.publish:
        publish_agent(project)
    else:
        run_existing_agent(project)


if __name__ == "__main__":
    main()
