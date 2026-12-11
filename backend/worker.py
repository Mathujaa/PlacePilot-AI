import os
from dotenv import load_dotenv
from app.ai_provider import GeminiAIProvider
from app.worker import run_worker_loop


def main() -> None:
    load_dotenv()
    provider = GeminiAIProvider()
    print("Starting PlacePilot AI background worker...")
    run_worker_loop(ai_provider=provider)


if __name__ == "__main__":
    main()
