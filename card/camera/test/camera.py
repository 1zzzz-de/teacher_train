import asyncio
import aiohttp
import json
from aiortc import RTCPeerConnection, VideoStreamTrack, RTCSessionDescription, RTCIceCandidate
import cv2
import numpy as np
import av
import sounddevice as sd
import queue
import threading
import logging
import time
import os
import mediapipe as mp
signaling_server = "127.0.0.1:15001"
# 配置日志：输出到控制台和文件
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('server.log'),  # 保存到 server.log
        logging.StreamHandler()  # 输出到控制台
    ]
)
logger = logging.getLogger(__name__)

pcs = set()
audio_queue = queue.Queue()

mp_selfie_segmentation = mp.solutions.selfie_segmentation
segmentation = mp_selfie_segmentation.SelfieSegmentation(model_selection=1)

def background_transparent(frame, pip_size):
    pip_w, pip_h = pip_size
    frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    results = segmentation.process(frame_rgb)
    mask = (results.segmentation_mask > 0.5).astype(np.uint8)
    if mask.shape[:2] != frame.shape[:2]:
        mask = cv2.resize(mask, (frame.shape[1], frame.shape[0]), interpolation=cv2.INTER_NEAREST)
    frame_with_transparent_bg = cv2.cvtColor(frame, cv2.COLOR_BGR2BGRA)
    frame_with_transparent_bg[mask == 0] = [0, 0, 0, 0]

    fg_bgra = frame_with_transparent_bg

    if fg_bgra.shape[:2] != (pip_h, pip_w):
        t_resize = time.time()
        fg_bgra = cv2.resize(fg_bgra, (pip_w, pip_h))
        alpha = fg_bgra[:, :, 3] / 255.0
        alpha = alpha[..., np.newaxis]
        #logging.info(f"Resize time: {(time.time() - t_resize) * 1000:.2f} ms")
    elif alpha is None or alpha.shape[:2] != fg_bgra.shape[:2]:
        alpha = fg_bgra[:, :, 3] / 255.0
        alpha = alpha[..., np.newaxis]
    return (fg_bgra, alpha)

def record_audio(duration, sample_rate=44100):
    def callback(indata, frames, time, status):
        audio_queue.put(indata.copy())
    try:
        stream = sd.InputStream(samplerate=sample_rate, channels=1, callback=callback)
        logger.info("Started audio recording")
        with stream:
            sd.sleep(int(duration * 1000))
        logger.info("Stopped audio recording")
    except Exception as e:
        logger.error(f"Audio recording error: {e}")

class ReceivedVideoTrack(VideoStreamTrack):
    def __init__(self, track):
        super().__init__()
        self.track = track

    async def recv(self):
        frame = await self.track.recv()
        return frame

def overlay_pip(background_frame, pip_frame, pip_size=(320, 240)):
    fg_bgra, alpha = pip_frame
    pip_w, pip_h = pip_size
    height, width = background_frame.shape[:2]

    # 仅刷新 PIP 区域
    t_start = time.time()
    pip_x, pip_y = width - pip_w - 10, height - pip_h - 10
    pip_region = background_frame[pip_y:pip_y + pip_h, pip_x:pip_x + pip_w, :3]
    fg_rgb = fg_bgra[:, :, :3]
    pip_region[...] = (fg_rgb * alpha + pip_region * (1 - alpha)).astype(np.uint8)
    logging.info(f"PIP blending time: {(time.time() - t_start) * 1000:.2f} ms")

    t_cvt = time.time()
    frame_bgr = cv2.cvtColor(background_frame, cv2.COLOR_BGRA2BGR)
    #logging.info(f"Color conversion time: {(time.time() - t_cvt) * 1000:.2f} ms")
    
    return frame_bgr


async def process_video_and_audio(output_path, duration=30):
    try:
        cap = cv2.VideoCapture(1)  # 打开摄像头
        if not cap.isOpened():
            logger.error("Cannot open webcam")
            raise Exception("Cannot open webcam")
        logger.info("Webcam opened successfully")

        # 获取视频属性
        width = 640  # 假设录屏分辨率
        height = 480
        fps = 30
        sample_rate = 44100

        # 设置输出视频
        container = av.open(output_path, mode='w')
        video_stream = container.add_stream('mpeg4', rate=fps)
        video_stream.width = width
        video_stream.height = height
        video_stream.pix_fmt = 'yuv420p'
        audio_stream = container.add_stream('mp3', rate=sample_rate)
        audio_stream.layout = 'mono'
        logger.info(f"Initialized video output: {output_path}")

        # 启动音频录制
        threading.Thread(target=record_audio, args=(duration, sample_rate), daemon=True).start()

        frame_count = 0
        start_time = asyncio.get_event_loop().time()
        while (asyncio.get_event_loop().time() - start_time) < duration:
            ret, pip_frame = cap.read()
            if not ret:
                logger.warning("Failed to capture webcam frame")
                break

            # 获取录屏帧
            try:
                frame = await video_track.recv()
                background_frame = frame.to_ndarray(format="rgb24")
                logger.debug("Received video frame from client")
            except Exception as e:
                logger.error(f"Error receiving video frame: {e}")
                continue

            # 转换为 BGR 格式以兼容 OpenCV
            background_frame = cv2.cvtColor(background_frame, cv2.COLOR_RGB2BGR)
            pip_frame = cv2.resize(pip_frame, (160, 120))  # PIP 大小

            pip_frame = background_transparent(pip_frame, (320, 240))

            # 叠加画中画
            result_frame = overlay_pip(background_frame, pip_frame, (320, 240))

            frame_count += 1
            if frame_count == 1:
                cv2.imwrite("test_frame.jpg", result_frame)
                logging.info("Saved first frame as test_frame.jpg")

            # if frame_bgr.shape[:2] != (height, width):
            #     raise ValueError(f"Frame size mismatch: {frame_bgr.shape[:2]} != {(height, width)}")
            # if frame_count % 1 == 0:
            #     print(f"im show {frame_count}")
            #     cv2.imshow("Recording with PIP", frame_bgr)
            #     print(f"im show {frame_count}--- ok!")
            # futures.append(executor.submit(media_saver.write_video_frame, frame_bgr))
            #logging.info(f"Write submission time: {(time.time() - t_write) * 1000:.2f} ms")

            if frame_count % 200 == 0:
                logging.info(f"Processed {frame_count} frames | Queue size: {queue.qsize()}")
                
            result_frame = cv2.cvtColor(result_frame, cv2.COLOR_BGR2RGB)
            video_frame = av.VideoFrame.from_ndarray(result_frame, format='rgb24')
            for packet in video_stream.encode(video_frame):
                container.mux(packet)

            # 处理音频
            try:
                audio_data = audio_queue.get_nowait()
                audio_frame = av.AudioFrame.from_ndarray(audio_data.T, format='fltp', layout='mono')
                audio_frame.sample_rate = sample_rate
                for packet in audio_stream.encode(audio_frame):
                    container.mux(packet)
                logger.debug("Processed audio frame")
            except queue.Empty:
                pass

            await asyncio.sleep(1/fps)

        # 结束编码
        for packet in video_stream.encode():
            container.mux(packet)
        for packet in audio_stream.encode():
            container.mux(packet)

        cap.release()
        container.close()
        logger.info(f"Video output completed: {output_path}, total frames: {frame_count}")
        if os.path.exists(output_path):
            logger.info(f"Output file size: {os.path.getsize(output_path) / 1024:.2f} KB")
        else:
            logger.error("Output file was not created")
    except Exception as e:
        logger.error(f"Error in process_video_and_audio: {e}")
        if 'cap' in locals():
            cap.release()
        if 'container' in locals():
            container.close()

async def run_server():
    global video_track
    pc = RTCPeerConnection()
    pcs.add(pc)
    logger.info("RTCPeerConnection initialized")

    @pc.on("track")
    def on_track(track):
        if track.kind == "video":
            global video_track
            video_track = ReceivedVideoTrack(track)
            logger.info("Received video track from client")
            asyncio.ensure_future(process_video_and_audio("output.mp4"))

    @pc.on("iceconnectionstatechange")
    async def on_iceconnectionstatechange():
        logger.info(f"ICE connection state changed to: {pc.iceConnectionState}")
        if pc.iceConnectionState == "failed":
            logger.error("ICE connection failed")
            await pc.close()

    @pc.on("icecandidate")
    async def on_icecandidate(candidate):
        if candidate:
            candidate_data = {
                "sdp": candidate.sdp,
                "sdpMid": candidate.sdpMid,
                "sdpMLineIndex": candidate.sdpMLineIndex
            }
            async with aiohttp.ClientSession() as session:
                await session.post(f'http://{signaling_server}/server-candidate', json=candidate_data)
            logger.debug(f"Sent ICE candidate: {candidate_data}")

    # 等待 offer
    while True:
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f'http://{signaling_server}/get-offer') as resp:
                    offer = await resp.json()
                    if offer.get("status") != "no offer":
                        # 转换为 RTCSessionDescription 对象
                        offer_sdp = RTCSessionDescription(sdp=offer["sdp"], type=offer["type"])
                        await pc.setRemoteDescription(offer_sdp)
                        logger.info("Set remote offer successfully")
                        break
        except Exception as e:
            logger.error(f"Error fetching offer: {e}")
        await asyncio.sleep(1)
    try:
        # 创建 answer
        answer = await pc.createAnswer()
        await pc.setLocalDescription(answer)
        answer_data = {"sdp": pc.localDescription.sdp, "type": pc.localDescription.type}
        async with aiohttp.ClientSession() as session:
            await session.post(f'http://{signaling_server}/answer', json=answer_data)
    except Exception as e:
        logger.error(f"Error creating/sending answer: {e}")

    try:  
        # 获取客户端 ICE 候选者
        async with aiohttp.ClientSession() as session:
            async with session.get(f'http://{signaling_server}/get-client-candidates') as resp:
                candidates = await resp.json()
                for candidate in candidates:
                    candidate_obj = RTCIceCandidate(
                        sdp=candidate["sdp"],
                        sdpMid=candidate.get("sdpMid"),
                        sdpMLineIndex=candidate.get("sdpMLineIndex")
                    )
                    await pc.addIceCandidate(candidate_obj)
    except Exception as e:
        logger.error(f"Error adding ICE candidates: {e}")

    # 心跳日志，监控服务端运行状态
    start_time = time.time()
    while time.time() - start_time < 40:
        logger.info(f"Server running, signaling state: {pc.signalingState}, ICE state: {pc.iceConnectionState}")
        await asyncio.sleep(5)

    try:
        await pc.close()
        pcs.remove(pc)
        logger.info("RTCPeerConnection closed")
    except Exception as e:
        logger.error(f"Error closing RTCPeerConnection: {e}")

    await asyncio.sleep(2)

if __name__ == "__main__":
    asyncio.run(run_server())