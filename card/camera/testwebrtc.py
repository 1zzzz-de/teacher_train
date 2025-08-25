import asyncio
import json
import cv2
import numpy as np
import av
from aiortc import RTCPeerConnection, MediaStreamTrack, RTCConfiguration, RTCSessionDescription, RTCIceCandidate
import websockets
import traceback
import queue
import logging
import time

import aiortc.mediastreams
# 配置日志
logging.basicConfig(level=logging.INFO)

# 全局配置
OUTPUT_PATH = 'output_realtime.mp4'
WEBSOCKET_PORT = 38081

class VideoReceiverTrack(MediaStreamTrack):
    """视频接收轨道，处理原始视频帧"""
    kind = "video"

    def __init__(self, track):
        super().__init__()
        self.track = track

    async def recv(self):
        try:
            frame = await self.track.recv()
            if frame is None:
                logging.info("接收到空视频帧")
                return None
            return frame
        except aiortc.mediastreams.MediaStreamError:
            print("MediaStreamError-------------------------------")
            return None  # 抑制错误并返回 None
        except Exception as e:
            logging.error(f"接收视频帧错误: {e}")
            return None

class AudioReceiverTrack(MediaStreamTrack):
    """音频接收轨道，处理原始音频帧并转换为左声道"""
    kind = "audio"

    def __init__(self, track):
        super().__init__()
        self.track = track

    async def recv(self):
        try:
            # 接收音频帧
            frame = await self.track.recv()
            if frame is None:
                logging.info("接收到空音频帧")
                return None
            return frame

        except aiortc.mediastreams.MediaStreamError:
            logging.info("音频流中断")
            return None
        except Exception as e:
            logging.error(f"接收音频帧错误: {e}")
            return None        
        
async def run_server(bg_video_queue, stop_event, start_signal):
    ice_servers=[]
    config = RTCConfiguration(iceServers=ice_servers)
    print("配置初始化:", [server.urls for server in config.iceServers])
    pc = RTCPeerConnection(configuration=config)

    """设置 PeerConnection 的事件处理器"""
    @pc.on("track")
    async def on_track(track):
        logging.info(f"收到轨道: {track.kind} (id: {track.id})")
        if track.kind == "video":
            asyncio.create_task(process_video_track(track))

    @pc.on("connectionstatechange")
    def on_connectionstatechange():
        logging.info(f"连接状态: {pc.connectionState}")
        if pc.connectionState in ["closed", "failed"]:
            logging.warning("连接状态异常，可能导致连接许可过期")
            stop_event.set()

    @pc.on("iceconnectionstatechange")
    def on_iceconnectionstatechange():
        logging.info(f"ICE连接状态: {pc.iceConnectionState}")
        if pc.iceConnectionState in ["disconnected", "failed"]:
            logging.warning("ICE连接状态异常，可能导致连接许可过期")

    @pc.on("icecandidate")
    async def on_icecandidate(event):
        if event.candidate:
            print(f"ICE Candidate: {event.candidate}")
            try:
                await pc._websocket.send(json.dumps({
                    "candidate": {
                        "sdpMid": event.candidate.sdpMid,
                        "sdpMLineIndex": event.candidate.sdpMLineIndex,
                        "candidate": event.candidate.sdp
                    }
                }))
                print("已发送 ICE 候选给客户端")
            except Exception as e:
                print(f"发送 ICE 候选失败: {e}")

    async def process_video_track(track):
        """处理视频轨道，添加透明背景并入队"""
        frame_count = 0
        receiver = VideoReceiverTrack(track)
        while not stop_event.is_set():
            frame = await receiver.recv()
            if frame is None:
                print("收到空帧或流中断，退出处理循环")
                #continue
                break
            try:
                frame_np = frame.to_ndarray(format="bgr24")
                if isinstance(frame_np, np.ndarray) and frame_np.ndim == 3 and frame_np.shape[2] == 3:
                    try:
                        timestamp = time.time()
                        bg_video_queue.put_nowait((timestamp, frame_np))
                    except queue.Full:
                        # 队列满时尝试清空1/4内容
                        try:
                            for _ in range(bg_video_queue.qsize() // 4):
                                bg_video_queue.get_nowait()
                            bg_video_queue.put_nowait((timestamp, frame_np))
                            logging.warning("队列已满，已清理部分旧帧并重新尝试")
                        except:
                            logging.warning("视频帧队列已满，丢弃当前帧")
                else:
                    logging.warning(f"Invalid frame format: {frame_np.shape if isinstance(frame_np, np.ndarray) else type(frame_np)}")
                
                frame_count += 1
                if frame_count % 200 == 0:
                    print(f"已处理 {frame_count} 个透明背景 | 队列大小: {bg_video_queue.qsize()}")
            except Exception as e:
                logging.error(f"帧处理错误: {e}")

    async def signaling_handler(websocket):
        pc._websocket = websocket
        logging.info("WebSocket 连接建立")
        async for message in websocket:
            try:
                data = json.loads(message)
                logging.info(f"收到客户端消息: {data}")
                if data.get("type") == "offer":
                    print("收到完整 Offer SDP:")
                    print(data["sdp"])
                    logging.info("收到 Offer，设置远程描述")
                    await pc.setRemoteDescription(RTCSessionDescription(sdp=data["sdp"], type=data["type"]))
                    answer = await pc.createAnswer()
                    await pc.setLocalDescription(RTCSessionDescription(sdp=answer.sdp, type=answer.type))
                    # 发送修改后的 Answer
                    answer_data = {
                        "sdp": pc.localDescription.sdp,
                        "type": pc.localDescription.type
                    }
                    await websocket.send(json.dumps(answer_data))
                elif data.get("candidate"):
                    candidate_data = data["candidate"]
                    print("收到 ICE 候选:", candidate_data)
                    if isinstance(candidate_data, dict) and "candidate" in candidate_data:
                        await pc.addIceCandidate(RTCIceCandidate(
                            sdpMid=candidate_data.get("sdpMid"),
                            sdpMLineIndex=candidate_data.get("sdpMLineIndex"),
                            candidate=candidate_data["candidate"]
                        ))
                    else:
                        print("无效的 ICE 候选格式，跳过")
            except Exception as e:
                logging.error(f"信令处理错误: {e}")
                traceback.print_exc()


    async with websockets.serve(signaling_handler, "0.0.0.0", WEBSOCKET_PORT):
        logging.info(f"WebRTC 服务器运行在 ws://0.0.0.0:{WEBSOCKET_PORT}")
        # 等待直到停止事件被设置
        while not stop_event.is_set():
            if bg_video_queue.qsize() > 0 and not start_signal.is_set():
                start_signal.set()
                logging.info("收到第一个背景视频帧，设置启动信号")
            await asyncio.sleep(0.1)
