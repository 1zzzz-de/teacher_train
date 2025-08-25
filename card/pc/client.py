import asyncio
import json
from aiortc import RTCPeerConnection, RTCConfiguration, RTCSessionDescription, RTCIceCandidate
import websockets
import traceback
from screen import ScreenVideoTrack

SERVER_WS_URL = "ws://192.168.1.14:38081"

class WebRTCClient:
    def __init__(self, ws_url=SERVER_WS_URL):
        self.ws_url = ws_url
        self.pc = RTCPeerConnection(configuration=RTCConfiguration())
        self.websocket = None
        self.video_track = None
        self.running = False

    async def setup_tracks(self):
        self.video_track = ScreenVideoTrack()
        self.pc.addTrack(self.video_track)

    def setup_handlers(self):
        @self.pc.on("connectionstatechange")
        def on_connectionstatechange():
            print(f"连接状态: {self.pc.connectionState}")
            if self.pc.connectionState in ["closed", "failed"]:
                self.running = False

        @self.pc.on("iceconnectionstatechange")
        def on_iceconnectionstatechange():
            print(f"ICE连接状态: {self.pc.iceConnectionState}")

        @self.pc.on("icecandidate")
        async def on_icecandidate(event):
            if event.candidate and self.websocket:
                await self.websocket.send(json.dumps({
                    "candidate": {
                        "sdpMid": event.candidate.sdpMid,
                        "sdpMLineIndex": event.candidate.sdpMLineIndex,
                        "candidate": event.candidate.sdp
                    }
                }))

    async def handle_signaling(self):
        async with websockets.connect(self.ws_url) as websocket:
            self.websocket = websocket
            
            offer = await self.pc.createOffer()
            await self.pc.setLocalDescription(offer)
            print(f"发送 Offer: {offer.sdp}...")
            await websocket.send(json.dumps({
                "sdp": offer.sdp,
                "type": offer.type
            }))

            async for message in websocket:
                data = json.loads(message)
                if data.get("type") == "answer":
                    print(f"收到服务器消息: {data}")
                    await self.pc.setRemoteDescription(
                        RTCSessionDescription(sdp=data["sdp"], type=data["type"])
                    )
                elif "candidate" in data and "candidate" in data["candidate"]:
                    print("收到 ICE 候选，添加候选")
                    await self.pc.addIceCandidate(
                        RTCIceCandidate(**data["candidate"])
                    )

    async def run(self):
        try:
            self.running = True
            await self.setup_tracks()
            self.setup_handlers()
            signaling_task = asyncio.create_task(self.handle_signaling())
            
            while self.running:
                await asyncio.sleep(0.01)
            signaling_task.cancel()
            
        except Exception as e:
            print(f"运行错误: {e}")
            traceback.print_exc()
        finally:
            await self.cleanup()

    async def cleanup(self):
        if self.pc:
            await self.pc.close()
        if self.video_track:
            self.video_track.stop()
        self.running = False

async def main():
    client = WebRTCClient()
    await client.run()

if __name__ == "__main__":
    asyncio.run(main())