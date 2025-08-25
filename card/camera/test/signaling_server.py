from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import List, Optional
import uvicorn

app = FastAPI()

# 定义数据模型
class SDP(BaseModel):
    sdp: str
    type: str

class Candidate(BaseModel):
    sdp: str
    sdpMid: Optional[str] = None
    sdpMLineIndex: Optional[int] = None

# 存储 SDP 和候选者
offer = None
answer = None
client_candidates = []
server_candidates = []

@app.post("/offer")
async def handle_offer(sdp: SDP):
    global offer
    offer = sdp.dict()
    return {"status": "offer received"}

@app.post("/answer")
async def handle_answer(sdp: SDP):
    global answer
    answer = sdp.dict()
    return {"status": "answer received"}

@app.post("/client-candidate")
async def handle_client_candidate(candidate: Candidate):
    client_candidates.append(candidate.dict())
    return {"status": "client candidate received"}

@app.post("/server-candidate")
async def handle_server_candidate(candidate: Candidate):
    server_candidates.append(candidate.dict())
    return {"status": "server candidate received"}

@app.get("/get-answer")
async def get_answer():
    if answer:
        return answer
    return {"status": "no answer"}

@app.get("/get-offer")
async def get_offer():
    if offer:
        return offer
    return {"status": "no offer"}

@app.get("/get-client-candidates")
async def get_client_candidates():
    return client_candidates

@app.get("/get-server-candidates")
async def get_server_candidates():
    return server_candidates

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=15001)