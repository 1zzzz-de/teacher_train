import asyncio
import aiohttp
import json
from aiortc import RTCPeerConnection, VideoStreamTrack, RTCSessionDescription, RTCIceCandidate
import cv2
import numpy as np
import mss
from getwindow import get_window_info
import platform
import av
import logging
import time

# 设置日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

signaling_server = "192.168.1.14:38081"
pcs = set()

class ScreenCaptureTrack(VideoStreamTrack):
    def __init__(self, window_title):
        super().__init__()
        self.sct = mss.mss()
        left, top, right, bottom = get_window_info(window_title)
        width = right - left
        height = bottom - top
        self.width = width - (width % 2)  # 调整为偶数
        self.height = height - (height % 2)  # 调整为偶数
        self.monitor = {"top": top, "left": left, "width": width, "height": height}
        self.frame_count = 0
        self.t_start = time.time()

    async def recv(self):
        t_read = time.time()
        try:
            screenshot = self.sct.grab(self.monitor)
            screen_frame = np.array(screenshot)

            frame_bgr = cv2.cvtColor(screen_frame, cv2.COLOR_BGRA2BGR)
            video_frame = av.VideoFrame.from_ndarray(frame_bgr, format='rgb24')
            pts, time_base = await self.next_timestamp()
            video_frame.pts = pts
            video_frame.time_base = time_base
        
            if self.frame_count % 100 == 0:
                print(f"客户端发送视频帧: {video_frame.width}x{video_frame.height}, {self.frame_count}, {video_frame.pts}， {video_frame.time_base}, send 100 video frame time is:",(time.time()-self.t_start))
            self.frame_count += 1
            # print("send one video frame: ",time.time()-t_read)
            return video_frame
        except Exception as e:
            logging.error(f"Error occurred: {e}")


async def run_client(window_title):
    pc = RTCPeerConnection()
    pcs.add(pc)

    # 添加屏幕捕获轨道
    video_track = ScreenCaptureTrack(window_title)
    pc.addTrack(video_track)

    @pc.on("icecandidate")
    async def on_icecandidate(candidate):
        if candidate:
            candidate_data = {
                "sdp": candidate.sdp,
                "sdpMid": candidate.sdpMid,
                "sdpMLineIndex": candidate.sdpMLineIndex
            }
            async with aiohttp.ClientSession() as session:
                await session.post(f'http://{signaling_server}/client-candidate', json=candidate_data)

    # 创建 offer
    offer = await pc.createOffer()
    await pc.setLocalDescription(offer)
    offer_data = {"sdp": pc.localDescription.sdp, "type": pc.localDescription.type}
    async with aiohttp.ClientSession() as session:
        await session.post(f'http://{signaling_server}/offer', json=offer_data)

    # 等待 answer，检查信令状态
    while pc.signalingState == "have-local-offer":
        async with aiohttp.ClientSession() as session:
            async with session.get(f'http://{signaling_server}/get-answer') as resp:
                answer = await resp.json()
                if answer.get("status") != "no answer":
                    logger.info(f"Received answer: {answer}")
                    # 转换为 RTCSessionDescription 对象
                    answer_sdp = RTCSessionDescription(sdp=answer["sdp"], type=answer["type"])
                    try:
                        logger.info("Set remote answer successfully")
                        break
                    except Exception as e:
                        logger.error(f"Failed to set remote answer: {e}")
                        return
        await asyncio.sleep(1)

    # 获取服务端 ICE 候选者
    async with aiohttp.ClientSession() as session:
        async with session.get(f'http://{signaling_server}/get-server-candidates') as resp:
            candidates = await resp.json()
            for candidate in candidates:
                candidate_obj = RTCIceCandidate(
                    sdp=candidate["sdp"],
                    sdpMid=candidate.get("sdpMid"),
                    sdpMLineIndex=candidate.get("sdpMLineIndex")
                )
                await pc.addIceCandidate(candidate_obj)

    await asyncio.sleep(30)  # 运行 30 秒以传输视频流

    # 优雅关闭
    try:
        await pc.close()
        pcs.remove(pc)
        logger.info("RTCPeerConnection closed")
    except Exception as e:
        logger.error(f"Error closing RTCPeerConnection: {e}")

    # 等待未完成任务
    await asyncio.sleep(2)  # 额外等待以确保清理完成

if __name__ == "__main__":
    window_title = "DP优化"
    if platform.system() == "Emscripten":
        asyncio.ensure_future(run_client(window_title))
    else:
        asyncio.run(run_client(window_title))