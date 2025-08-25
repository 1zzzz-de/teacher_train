import cv2
import av
import numpy as np
import mss
import time
import os
import logging
from getwindow import get_window_info2
from multiprocessing.queues import Empty
logging.basicConfig(level=logging.INFO, format='%(processName)s: %(message)s')
from concurrent.futures import ThreadPoolExecutor
import fractions 
out = None
sct = None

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

def consume_audio_queue(audio_queue, media_saver, stop_event):
    logging.info("音频消费者线程已启动")
    try:
        while not stop_event.is_set():
            try:
                audio_data, sample_rate, samples, pts, time_base = audio_queue.get(timeout=1.0)
                
                audio_data = audio_data.flatten()
                if audio_data.dtype != np.float32:
                    audio_data = audio_data.astype(np.float32) / 32768.0

                left_channel = audio_data[0::2]  # [L1, L2, ...]
                right_channel = audio_data[1::2]  # [R1, R2, ...]
                
                # 构造立体声
                audio_data = np.stack([left_channel, right_channel], axis=0)
                audio_frame = av.AudioFrame.from_ndarray(
                    audio_data.reshape(2, -1), format='fltp', layout='stereo'
                )
                audio_frame.sample_rate = sample_rate
                audio_frame.pts = pts  # 使用原始 PTS
                audio_frame.time_base = time_base
                media_saver.write_audio_frame(audio_frame)
            except Empty:
                logging.debug("音频队列为空，等待数据")
                continue
            except Exception as e:
                logging.error(f"音频消费者处理出错: {e}")
                continue
    finally:
        logging.info("音频消费者线程已停止")

def main(queue, audio_queue, stop_event):
    global  sct
    
    window_title = "DP优化"
    output_file = "output_pip.mp4"
    pip_position = "bottom-right"
    pip_size = (320, 240)
    fps = 30
    
    futures = []

    left, top, right, bottom = get_window_info2(window_title)
    width = right - left  # 1438
    height = bottom - top  # 742

    width = width - (width % 2)  # 调整为偶数
    height = height - (height % 2)  # 调整为偶数

    # 使用 av 替代 cv2.VideoWriter
    media_saver = MediaSaver(output_file)
    media_saver.add_video_stream(width, height, fps)
    media_saver.add_audio_stream(48000,2)
    try:
        sct = mss.mss()
        monitor = {"top": top, "left": left, "width": width, "height": height}

        executor = ThreadPoolExecutor(max_workers=1)

        # 启动音频消费者线程
        import threading
        audio_thread = threading.Thread(target=consume_audio_queue, args=(audio_queue, media_saver, stop_event), daemon=True)
        audio_thread.start()
        logging.info(f"音频线程存活状态: {audio_thread.is_alive()}")
        time.sleep(1)  # 确保线程启动
        logging.info(f"音频线程再次确认存活状态: {audio_thread.is_alive()}")

        
        logging.info(f"Starting screen recording for '{window_title}', PIP position: {pip_position}")
        frame_count = 0
        start_time = time.time()
        pip_w, pip_h = pip_size
        alpha = None
        # 预分配背景帧缓冲区
        background_frame = None

        while not stop_event.is_set():
            t_frame_start = time.time()

            # 低频更新背景
            if frame_count % 5 == 0 or background_frame is None:
                t_sct = time.time()
                screenshot = sct.grab(monitor)
                screen_frame = np.array(screenshot)
                background_frame = screen_frame.copy()
                #logging.info(f"Screen capture time: {(time.time() - t_sct) * 1000:.2f} ms")
            else:
                screen_frame = background_frame.copy()

            t_get = time.time()
            try:
                fg_bgra, frame_pts, frame_timebase = queue.get(timeout=1.0)
            except Empty:
                continue

            #logging.info(f"Queue get time: {(time.time() - t_get) * 1000:.2f} ms")

            if fg_bgra.shape[:2] != (pip_h, pip_w):
                t_resize = time.time()
                fg_bgra = cv2.resize(fg_bgra, (pip_w, pip_h))
                alpha = fg_bgra[:, :, 3] / 255.0
                alpha = alpha[..., np.newaxis]
                #logging.info(f"Resize time: {(time.time() - t_resize) * 1000:.2f} ms")
            elif alpha is None or alpha.shape[:2] != fg_bgra.shape[:2]:
                alpha = fg_bgra[:, :, 3] / 255.0
                alpha = alpha[..., np.newaxis]

            alpha_channel = fg_bgra[:, :, 3]
            #logging.info(f"Alpha channel stats - mean: {alpha_channel.mean():.2f}, min: {alpha_channel.min()}, max: {alpha_channel.max()}")

            # 仅刷新 PIP 区域
            t_start = time.time()
            pip_x, pip_y = width - pip_w - 10, height - pip_h - 10
            pip_region = screen_frame[pip_y:pip_y + pip_h, pip_x:pip_x + pip_w, :3]
            fg_rgb = fg_bgra[:, :, :3]
            pip_region[...] = (fg_rgb * alpha + pip_region * (1 - alpha)).astype(np.uint8)
            #logging.info(f"PIP blending time: {(time.time() - t_start) * 1000:.2f} ms")

            t_cvt = time.time()
            frame_bgr = cv2.cvtColor(screen_frame, cv2.COLOR_BGRA2BGR)
            #logging.info(f"Color conversion time: {(time.time() - t_cvt) * 1000:.2f} ms")
            
            frame_count += 1
            if frame_count == 1:
                cv2.imwrite("test_frame.jpg", frame_bgr)
                logging.info("Saved first frame as test_frame.jpg")

            if frame_bgr.shape[:2] != (height, width):
                raise ValueError(f"Frame size mismatch: {frame_bgr.shape[:2]} != {(height, width)}")


            if frame_count % 1 == 0:
                cv2.imshow("Recording with PIP", frame_bgr)

            futures.append(executor.submit(media_saver.write_video_frame, frame_bgr))
            #logging.info(f"Write submission time: {(time.time() - t_write) * 1000:.2f} ms")

            if frame_count % 200 == 0:
                logging.info(f"Processed {frame_count} frames | Queue size: {queue.qsize()}")

            if cv2.waitKey(1) & 0xFF == ord('q'):
                stop_event.set()
        logging.info("Processing remaining frames in queue...")
        while not queue.empty() or not audio_queue.empty():
            try:
                fg_bgra = queue.get_nowait()
                if fg_bgra.shape[:2] != (pip_h, pip_w):
                    fg_bgra = cv2.resize(fg_bgra, (pip_w, pip_h))
                    alpha = fg_bgra[:, :, 3] / 255.0
                    alpha = alpha[..., np.newaxis]
                pip_region = screen_frame[pip_y:pip_y + pip_h, pip_x:pip_x + pip_w, :3]
                pip_region[...] = (fg_bgra[:, :, :3] * alpha + pip_region * (1 - alpha)).astype(np.uint8)
                frame_bgr = cv2.cvtColor(screen_frame, cv2.COLOR_BGRA2BGR)

                futures.append(executor.submit(media_saver.write_video_frame, frame_bgr))
                frame_count += 1
            except Empty:
                break

        logging.info(f"Total frames written: {frame_count}")

    except Exception as e:
        logging.error(f"Error occurred: {e}")
    finally:
        logging.info("Waiting for all frames to be written...")
        for future in futures:
            try:
                future.result()
            except Exception as e:
                logging.error(f"视频帧写入失败: {e}")
        stop_event.set()
        audio_thread.join(timeout=10)
        if audio_thread.is_alive():
            logging.warning("音频线程未在超时时间内停止")
        logging.info("Stopping screen process...")
        if media_saver:
            media_saver.close()
        if sct is not None:
            sct.close()
        logging.info("Screen process resources released")