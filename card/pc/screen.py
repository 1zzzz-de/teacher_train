import cv2
import av
import numpy as np
import mss
import time
import logging
from getwindow import get_window_info
logging.basicConfig(level=logging.INFO, format='%(processName)s: %(message)s')

from aiortc import VideoStreamTrack
class ScreenVideoTrack(VideoStreamTrack):
    def __init__(self,  capture_window = "DP优化"):
        super().__init__()
        self.capture_window = capture_window
        left, top, right, bottom = get_window_info(capture_window)
        width = right - left
        height = bottom - top
        self.width = width - (width % 2)  # 调整为偶数
        self.height = height - (height % 2)  # 调整为偶数
        self.sct = mss.mss()
        self.monitor = {"top": top, "left": left, "width": width, "height": height}
        self.frame_count = 0
        self.t_start = time.time()
        self.last_frame = None  # 缓存最新帧
        self.last_read_time = None
        self.fps_samples = []
        self.target_interval = 1 / 30  # 目标帧间隔 0.0333 秒

    async def recv(self):
        t_read = time.time()
        try:
            # 帧率控制：如果距离上次读取时间小于目标间隔，则返回缓存的帧
            if self.last_read_time is not None and (t_read - self.last_read_time) < self.target_interval:
                if self.last_frame is not None:
                    pts, time_base = await self.next_timestamp()
                    self.last_frame.pts = pts
                    self.last_frame.time_base = time_base
                    self.frame_count += 1
                    if self.frame_count % 100 == 0:
                        print(f"客户端发送缓存视频帧: {self.last_frame.width}x{self.last_frame.height}, {self.frame_count}, {self.last_frame.pts}， {self.last_frame.time_base}, send 100 video frame time is:", (time.time()-self.t_start))
                    return self.last_frame
                else:
                    # 如果没有缓存帧，继续抓取新帧
                    pass

            screenshot = self.sct.grab(self.monitor)
            screen_frame = np.array(screenshot)

            frame_bgr = cv2.cvtColor(screen_frame, cv2.COLOR_BGRA2BGR)
            video_frame = av.VideoFrame.from_ndarray(frame_bgr, format='rgb24')
            pts, time_base = await self.next_timestamp()
            video_frame.pts = pts
            video_frame.time_base = time_base
            
            # 更新缓存帧和读取时间
            self.last_frame = video_frame
            self.last_read_time = t_read
            
            if self.frame_count % 100 == 0:
                print(f"客户端发送视频帧: {video_frame.width}x{video_frame.height}, {self.frame_count}, {video_frame.pts}， {video_frame.time_base}, send 100 video frame time is:", (time.time()-self.t_start))
            self.frame_count += 1
            return video_frame
        except Exception as e:
            logging.error(f"抓取屏幕内容时出错: {e}")
            if self.last_frame is not None:
                # 如果出错，返回缓存的帧以保持流畅性
                pts, time_base = await self.next_timestamp()
                self.last_frame.pts = pts
                self.last_frame.time_base = time_base
                self.frame_count += 1
                return self.last_frame
            else:
                raise e
