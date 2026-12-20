"""Redis consumer started as `python -m app.worker` in worker containers."""
import json
import os
from redis import Redis
from .main import Report, Sessions, create_run

def main():
    queue=Redis.from_url(os.getenv("REDIS_URL","redis://redis:6379/0"))
    while True:
        _,raw=queue.brpop("canarygate:reports")
        with Sessions() as db:
            create_run(Report.model_validate(json.loads(raw)),db)
if __name__=="__main__":main()
