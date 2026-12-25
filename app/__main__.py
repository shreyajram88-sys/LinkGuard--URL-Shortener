import os

import uvicorn

from app import logs

if __name__ == "__main__":
    logs.configure()
    uvicorn.run(
        "app.main:create_app", factory=True,
        host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")),
        workers=1,  # cache, limiter and click queue are in-process
        access_log=False, log_config=None,
        proxy_headers=False)  # X-Forwarded-For is handled in rate_limit.py
