import os
import asyncio
from fastapi import FastAPI
app=FastAPI(title="CanaryGate demo targets")
@app.get("/{version}/health")
async def health(version:str):return {"version":version,"ok":True}
@app.get("/{version}/api/users/{user_id}")
async def user(version:str,user_id:int):
    if version=="v2" and os.getenv("CANARY_LATENCY_SPIKE","false")=="true":await asyncio.sleep(float(os.getenv("CANARY_LATENCY_SECONDS","0.05")))
    response={"id":user_id,"name":"Ada Lovelace","email":"ada@example.test"}
    if version=="v2" and os.getenv("CANARY_SCHEMA_DRIFT","false")=="true":response.pop("email");response["id"]=str(user_id)
    return response
