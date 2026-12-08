import asyncio
import json

from agent import Agent
from tools import tool


@tool(description="Get the current weather for a city.")
async def get_weather(city: str) -> str:
    return "The weather is sunny and 72°F."


async def main() -> None:
    agent = Agent(
        instructions=(
            "You are a connectivity test. Use get_weather to answer the question, "
            "then return a short JSON response."
        ),
        tools=[get_weather],
    )
    response = await agent.run("What is the weather in New York?")
    print(json.dumps(response, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
