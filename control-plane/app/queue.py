"""Redis job queue seam. Workers can consume serialized reports independently of HTTP."""
import os
import json
from redis import Redis

def enqueue(report: dict) -> None:
    Redis.from_url(os.getenv("REDIS_URL", "redis://redis:6379/0")).lpush("canarygate:reports", json.dumps(report))
