import asyncio
import json
import cv2
from aiortc import RTCPeerConnection, VideoStreamTrack, AudioStreamTrack, RTCConfiguration, RTCSessionDescription, RTCIceCandidate
import websockets
import av  # 直接使用 av
import pyaudio
import numpy as np
import traceback
import wave
from fractions import Fraction
import time

SERVER_WS_URL = "ws://192.168.1.30:38081"



class MediaSaver:
    def __init__(self, filename):
        self.filename = filename
        self.container = av.open(filename, mode='w')
        self.video_stream = None
        self.audio_stream = None
        self.video_pts = 0
        self.audio_pts = 0
        self.audio_resampler = None
        self.audio_buffer = []  # 恢复缓冲区
        self.buffered_samples = 0
        
    def add_video_stream(self, width=640, height=480, framerate=15):
        """添加视频流"""
        self.video_stream = self.container.add_stream('h264', rate=framerate)
        self.video_stream.width = width
        self.video_stream.height = height
        self.video_stream.pix_fmt = 'yuv420p'
        self.video_stream.bit_rate = 2000000
        self.video_stream.options = {'bf': '0'}
        # 显式设置 time_base
        self.video_stream.time_base = fractions.Fraction(1, framerate)
        if self.video_stream.time_base is None:
            logging.error("time_base 设置失败，强制使用 1/30")
            self.video_stream.time_base = fractions.Fraction(1, 30)
        
        print("----------------------------------------------------------self.video_stream.time_base is:",self.video_stream.time_base)

    def add_audio_stream(self, sample_rate=48000, channels=2):
        """添加音频流"""
        self.audio_stream = self.container.add_stream('aac', rate=sample_rate)
        self.audio_stream.layout = 'stereo'
        self.audio_stream.format = 'fltp'
        self.audio_stream.bit_rate = 128000
        self.audio_stream.time_base = fractions.Fraction(1, sample_rate)
        logging.info(f"音频流初始化: 采样率={self.audio_stream.rate}, 时间基={self.audio_stream.time_base}")

    def write_video_frame(self, frame):
        frame_yuv = cv2.cvtColor(frame, cv2.COLOR_BGR2YUV_I420)
    
        # 创建 AV.VideoFrame，指定 YUV420 格式
        video_frame = av.VideoFrame.from_ndarray(frame_yuv, format='yuv420p')
        video_frame.pts = self.video_pts

        for i, packet in enumerate(self.video_stream.encode(video_frame)):
            #print(f"Packet {i}: pts={packet.pts}, keyframe={packet.is_keyframe}")
            self.container.mux(packet)
        self.video_pts += 1 

    def write_audio_frame(self, frame):
        if frame.sample_rate != self.audio_stream.rate:
            logging.warning(f"采样率不匹配: 帧={frame.sample_rate}, 流={self.audio_stream.rate}")
            return
        
        packet = self.audio_stream.encode(frame)
        self.audio_pts += frame.pts
        if packet:
            self.container.mux(packet)

    def close(self):
        try:
            if self.video_stream:
                logging.info("刷新视频流缓冲区...")
                packet = self.video_stream.encode(None)
                while packet:
                    self.container.mux(packet)
                    packet = self.video_stream.encode(None)
            if self.audio_stream:
                logging.info("刷新音频流缓冲区...")
                packet = self.audio_stream.encode(None)
                while packet:
                    self.container.mux(packet)
                    packet = self.audio_stream.encode(None)
            self.container.close()
            logging.info(f"音视频已保存到 {self.container.name}, 文件大小: {os.path.getsize(self.container.name)} bytes")
        except Exception as e:
            logging.error(f"关闭容器时出错: {e}")
            if self.container:
                self.container.close()  # 强制关闭


class CameraTrack(VideoStreamTrack):
    def __init__(self, device="/dev/video0"):
    #     super().__init__()
    #     self.cap = cv2.VideoCapture(device)
    #     if not self.cap.isOpened():
    #         raise RuntimeError(f"无法打开摄像头设备 {device}")
    #     self.frame_count = 0
    #     self.t_start=time.time()

        super().__init__()
        self.cap = cv2.VideoCapture(device)
        if not self.cap.isOpened():
            raise RuntimeError(f"无法打开摄像头设备 {device}")
        # 强制设置帧率和格式
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
        self.cap.set(cv2.CAP_PROP_FPS, 30)
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        fps = self.cap.get(cv2.CAP_PROP_FPS)
        width = self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)
        height = self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
        print(f"摄像头配置: 帧率={fps}, 分辨率={width}x{height}, 格式=MJPG")
        self.frame_count = 0
        self.t_start = time.time()
        self.last_frame = None  # 缓存最新帧
        self.last_read_time = None
        self.fps_samples = []
        self.target_interval = 1 / 30  # 目标帧间隔 0.0333 秒
    async def recv(self):
        t_read = time.time()
        ret, frame = self.cap.read()
        if not ret:
            print("无法读取视频帧")
            return None
        video_frame = av.VideoFrame.from_ndarray(frame, format='bgr24')
        pts, time_base = await self.next_timestamp()

        video_frame.pts = pts
        video_frame.time_base = time_base
      
        # video_frame = frame
        if self.frame_count % 100 == 0:
            print(f"客户端发送视频帧: {video_frame.width}x{video_frame.height}, {self.frame_count}, {video_frame.pts}， {video_frame.time_base}, send 100 video frame time is:",(time.time()-self.t_start))
        self.frame_count += 1
        print("send one video frame: ",time.time()-t_read)
        return video_frame

    def stop(self):
        if self.cap and self.cap.isOpened():
            self.cap.release()

class MicrophoneTrack(AudioStreamTrack):
    def __init__(self, device_index=2, sample_rate=48000):
        super().__init__()
        self.audio = pyaudio.PyAudio()
        self.sample_rate = sample_rate
        self.sample_number = 1024  # 960 样本
        
        dev_info = self.audio.get_device_info_by_index(device_index)
        if dev_info['maxInputChannels'] < 1:
            raise ValueError(f"设备 {dev_info['name']} 不支持音频输入")

        self.stream = self.audio.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=sample_rate,
            input=True,
            input_device_index=device_index,
            frames_per_buffer=self.sample_number
        )
        
        self.wf = wave.open("mic_raw.wav", 'wb')
        self.wf.setnchannels(1)
        self.wf.setsampwidth(2)
        self.wf.setframerate(sample_rate)
        self._frame_count = 0

    async def next_timestamp(self):
        pts = self._frame_count * self.sample_number
        self._frame_count += 1
        return int(pts), Fraction(1, self.sample_rate)

    async def recv(self):
        try:
            data = self.stream.read(self.sample_number, exception_on_overflow=False)
            audio_data = np.frombuffer(data, dtype=np.int16)
            self.wf.writeframes(audio_data.tobytes())

            # 使用 av.AudioFrame
            audio_frame = av.AudioFrame.from_ndarray(
                audio_data.reshape(1, -1),  # 单声道，(960, 1)
                format='s16',
                layout='mono'
            )
            audio_frame.sample_rate = self.sample_rate
            pts, time_base = await self.next_timestamp()
            #print(f"调试: pts 类型={type(pts)}, 值={pts}, time_base 类型={type(time_base)}, 值={time_base}")
            audio_frame.pts = int(pts)
            audio_frame.time_base = time_base

            if self._frame_count % 100 == 0:
                print(f"客户端发送音频帧: pts={audio_frame.pts}, time_base={audio_frame.time_base}, frame_count={self._frame_count}")
            return audio_frame
        except Exception as e:
            print(f"客户端音频帧错误: {e}")
            traceback.print_exc()
            return None

    def stop(self):
        if self.stream:
            self.stream.stop_stream()
            self.stream.close()
        if self.audio:
            self.audio.terminate()
        if self.wf:
            self.wf.close()

class WebRTCClient:
    def __init__(self, ws_url=SERVER_WS_URL):
        self.ws_url = ws_url
        self.pc = RTCPeerConnection(configuration=RTCConfiguration())
        self.websocket = None
        self.video_track = None
        self.audio_track = None
        self.running = False

    async def setup_tracks(self):
        self.video_track = CameraTrack()
        self.audio_track = MicrophoneTrack()
        self.pc.addTrack(self.video_track)
        self.pc.addTrack(self.audio_track)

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
        if self.audio_track:
            self.audio_track.stop()
        self.running = False

async def main():
    client = WebRTCClient()
    await client.run()

if __name__ == "__main__":
    asyncio.run(main())