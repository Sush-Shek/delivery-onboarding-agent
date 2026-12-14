"""``python -m onboarding_agent`` starts the HTTP server."""

import uvicorn

from onboarding_agent.config import get_settings

if __name__ == "__main__":
    settings = get_settings()
    uvicorn.run(
        "onboarding_agent.main:app", host=settings.host, port=settings.port, log_config=None
    )
