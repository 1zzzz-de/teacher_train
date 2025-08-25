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
import mediapipe as mp
import aiortc.mediastreams
# 配置日志
logging.basicConfig(level=logging.INFO)

# 全局配置
OUTPUT_PATH = 'output_realtime.mp4'
WEBSOCKET_PORT = 38081

# MediaPipe 初始化
mp_selfie_segmentation = mp.solutions.selfie_segmentation
segmentation = mp_selfie_segmentation.SelfieSegmentation(model_selection=1)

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
            # frame_np = frame.to_ndarray(format='bgr24')
            # new_frame = av.VideoFrame.from_ndarray(frame_np, format='bgr24')
            # new_frame.pts = frame.pts
            # new_frame.time_base = frame.time_base
            # return new_frame
            #print(f"收到视频帧：pts:{frame.pts}, time_Base:{frame.time_base}")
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
        
async def run_server(frame_queue, audio_queue, stop_event):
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
        elif track.kind == "audio":
            asyncio.create_task(process_audio_track(track))

    @pc.on("connectionstatechange")
    def on_connectionstatechange():
        logging.info(f"连接状态: {pc.connectionState}")
        if pc.connectionState in ["closed", "failed"]:
            stop_event.set()

    @pc.on("iceconnectionstatechange")
    def on_iceconnectionstatechange():
        logging.info(f"ICE连接状态: {pc.iceConnectionState}")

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
            frame_np = frame.to_ndarray(format="bgr24")
            frame_rgb = cv2.cvtColor(frame_np, cv2.COLOR_BGR2RGB)
            results = segmentation.process(frame_rgb)
            mask = (results.segmentation_mask > 0.5).astype(np.uint8)
            if mask.shape[:2] != frame_np.shape[:2]:
                mask = cv2.resize(mask, (frame_np.shape[1], frame_np.shape[0]), interpolation=cv2.INTER_NEAREST)
            frame_with_transparent_bg = cv2.cvtColor(frame_np, cv2.COLOR_BGR2BGRA)
            frame_with_transparent_bg[mask == 0] = [0, 0, 0, 0]

            try:
                frame_queue.put_nowait((frame_with_transparent_bg, frame.pts, frame.time_base))
                frame_count += 1
                if frame_count % 200 == 0:
                    print(f"已处理 {frame_count} 个透明背景 | 队列大小: {frame_queue.qsize()}")
            except queue.Full:
                logging.warning("视频帧队列已满，丢弃帧")

    import wave

    async def process_audio_track(track):
        """处理音频轨道，调整格式并入队，同时保存到本地 WAV 文件"""
        receiver = AudioReceiverTrack(track)
        wf = wave.open("s16_audio.wav", 'wb')
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(48000)
        total_samples = 0
        frame_count = 0
        logging.info("开始处理音频轨道")
        try:
            while True:
                frame = await receiver.recv()
                if frame is None:
                    print("收到空帧或流中断，退出处理循环")
                    #continue
                    break
                audio_data = frame.to_ndarray()
                #logging.info(f"收到音频帧，样本数: {frame.samples}, 数据类型: {audio_data.dtype}, {audio_data.shape[0]}, {frame.layout}, {frame.layout.channels}, {audio_data},{len(audio_data)},{len(audio_data[0])},{audio_data.shape}")
                wf.writeframes(audio_data.tobytes())

                try:
                    audio_queue.put_nowait((audio_data, frame.sample_rate, frame.samples, frame.pts, frame.time_base))
                    frame_count += 1
                    if frame_count % 200 == 0:
                        print(f"已处理 {frame_count} 个音频帧 | 队列大小: {frame_queue.qsize()}")
                except queue.Full:
                    pass
                    #logging.warning("音频帧队列已满，丢弃帧")
        except Exception as e:
            logging.error(f"音频处理错误: {e}")
            traceback.print_exc()
        finally:
            wf.close()
            logging.info(f"保存 s16_audio.wav，累计样本: {total_samples}")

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
        await asyncio.Future()