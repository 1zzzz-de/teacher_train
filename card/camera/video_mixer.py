import cv2
import numpy as np
import time
import logging
import av
from multiprocessing import Event
from fractions import Fraction

logging.basicConfig(level=logging.INFO, format='%(processName)s: %(message)s')

class VideoMixer:
    def __init__(self, bg_queue, pip_queue, audio_queue, encoded_video_queue, encoded_audio_queue, output_file=None, queue_size=100):
        self.bg_queue = bg_queue  # 背景视频队列
        self.pip_queue = pip_queue  # PIP视频队列
        self.audio_queue = audio_queue  # 音频队列
        self.encoded_video_queue = encoded_video_queue  # 编码视频队列
        self.encoded_audio_queue = encoded_audio_queue  # 编码音频队列
        self.queue_size = queue_size  # 设置队列大小以避免放入失败
        if output_file is None:
            import datetime
            output_file = f"output_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4"
        self.output_file = output_file
        self.container = None
        self.video_stream = None
        self.audio_stream = None
        self.pip_size = (320, 240)  # PIP窗口大小
        self.running = False

    def initialize(self):
        """初始化输出容器和流"""
        # 不在此初始化容器和流，编码和文件写入将在单独的进程中处理
        self.start_time = None
        self.video_pts_offset = 0
        self.audio_pts_offset = 0
        self.first_video_timestamp = None
        self.first_audio_timestamp = None

    def mix_frames(self, bg_frame, pip_frame):
        # """GPU加速的PIP合成(支持透明通道)"""
        # try:
        #     # 使用CUDA加速的转换和混合
        #     gpu_bg = cv2.cuda_GpuMat()
        #     gpu_pip = cv2.cuda_GpuMat()
            
        #     # 上传到GPU
        #     gpu_bg.upload(bg_frame)
        #     if bg_frame.shape[2] == 4:
        #         gpu_bg = cv2.cuda.cvtColor(gpu_bg, cv2.COLOR_BGRA2BGR)
            
        #     gpu_pip.upload(pip_frame)
        #     gpu_pip = cv2.cuda.resize(gpu_pip, self.pip_size)
            
        #     # 计算PIP位置
        #     pip_x = bg_frame.shape[1] - self.pip_size[0] - 10
        #     pip_y = bg_frame.shape[0] - self.pip_size[1] - 10
            
        #     if pip_frame.shape[2] == 4:
        #         # GPU加速的alpha混合
        #         alpha = cv2.cuda.split(gpu_pip)[3]
        #         alpha = cv2.cuda.multiply(alpha, 1.0/255.0)
                
        #         # 提取RGB并混合
        #         b,g,r,_ = cv2.cuda.split(gpu_pip)
        #         gpu_pip_rgb = cv2.cuda.merge([b,g,r])
                
        #         bg_region = cv2.cuda_GpuMat(gpu_bg, 
        #             (pip_x, pip_y, self.pip_size[0], self.pip_size[1]))
                
        #         # result = pip*alpha + bg*(1-alpha)
        #         term1 = cv2.cuda.multiply(gpu_pip_rgb, alpha)
        #         term2 = cv2.cuda.multiply(bg_region, cv2.cuda.subtract(1.0, alpha))
        #         result = cv2.cuda.add(term1, term2)
                
        #         # 下载回CPU并替换区域
        #         result.download(
        #             gpu_bg[pip_y:pip_y+self.pip_size[1], 
        #             pip_x:pip_x+self.pip_size[0]])
        #     else:
        #         # 无透明通道直接覆盖
        #         gpu_pip.download(
        #             gpu_bg[pip_y:pip_y+self.pip_size[1], 
        #             pip_x:pip_x+self.pip_size[0]])
            
        #     return gpu_bg.download()
        # except Exception as e:
        #     # 回退到CPU实现
        #     logging.warning(f"GPU加速失败，回退到CPU实现: {str(e)}")
        if bg_frame.shape[2] == 4:
            bg_frame = cv2.cvtColor(bg_frame, cv2.COLOR_BGRA2BGR)
        
        pip_frame = cv2.resize(pip_frame, self.pip_size)
        pip_x = bg_frame.shape[1] - self.pip_size[0] - 10
        pip_y = bg_frame.shape[0] - self.pip_size[1] - 10
        
        if pip_frame.shape[2] == 4:
            # CPU实现alpha混合
            alpha = pip_frame[:,:,3] / 255.0
            alpha = cv2.merge([alpha, alpha, alpha])
            pip_rgb = pip_frame[:,:,:3]
            
            bg_region = bg_frame[pip_y:pip_y+self.pip_size[1], 
                                pip_x:pip_x+self.pip_size[0]]
            
            # result = pip*alpha + bg*(1-alpha)
            bg_frame[pip_y:pip_y+self.pip_size[1], 
                    pip_x:pip_x+self.pip_size[0]] = (
                        pip_rgb * alpha + 
                        bg_region * (1.0 - alpha))
        else:
            # 无透明通道直接覆盖
            bg_frame[pip_y:pip_y+self.pip_size[1], 
                    pip_x:pip_x+self.pip_size[0]] = pip_frame
        return bg_frame

    def run(self, stop_event):
        """主处理循环"""
        self.running = True
        self.initialize()
        count = 0
        try:
            while not stop_event.is_set() and self.running:
                # 获取背景帧和PIP帧，记录时间消耗
                bg_frame_data = None
                pip_frame_data = None
                start_time = time.time()
                try:
                    if not self.bg_queue.empty():
                        bg_frame_data = self.bg_queue.get(timeout=0.01)
                    if not self.pip_queue.empty():
                        pip_frame_data = self.pip_queue.get(timeout=0.01)
                except Exception as e:
                    logging.warning(f"队列获取失败: {e}")
                queue_get_time = time.time() - start_time
                if queue_get_time > 0.033:  # 超过每帧预算时间则记录警告
                    logging.warning(f"队列获取时间超出预算: {queue_get_time:.3f}s (目标 < 0.033s)")
                else:
                    pass
                    #logging.info(f"队列获取时间: {queue_get_time:.3f}s")
                
                if bg_frame_data and pip_frame_data:
                    bg_timestamp, bg_frame = bg_frame_data if isinstance(bg_frame_data, tuple) else (time.time(), bg_frame_data)
                    pip_timestamp, pip_frame = pip_frame_data if isinstance(pip_frame_data, tuple) else (time.time(), pip_frame_data)
                    
                    if self.start_time is None:
                        if self.first_video_timestamp is None:
                            self.first_video_timestamp = min(bg_timestamp, pip_timestamp)
                        if self.first_audio_timestamp is not None:
                            self.start_time = min(self.first_video_timestamp, self.first_audio_timestamp)
                            self.video_pts_offset = 0
                    
                    # 计算视频帧的PTS
                    video_time = (bg_timestamp - (self.start_time if self.start_time else self.first_video_timestamp))
                    video_pts = int(video_time * 30) + self.video_pts_offset
                    
                    # 合成并编码视频帧，记录时间消耗
                    start_time = time.time()
                    mixed_frame = self.mix_frames(bg_frame, pip_frame)
                    mix_time = time.time() - start_time
                    if mix_time > 0.033:  # 超过每帧预算时间则记录警告
                        logging.warning(f"视频合成时间超出预算: {mix_time:.3f}s (目标 < 0.033s)")
                    else:
                        logging.info(f"视频合成时间: {mix_time:.3f}s")
                    
                    # 将原始数据放入编码队列，而不是VideoFrame对象
                    try:
                        if self.encoded_video_queue.qsize() < self.queue_size:
                            self.encoded_video_queue.put_nowait((video_pts, mixed_frame))
                            self.video_pts_offset += 1
                        else:
                            logging.warning("视频编码队列已满，丢弃帧")
                    except Exception as e:
                        logging.warning(f"视频编码队列放入失败: {e}")
                    
                    # logging.info(f"视频处理时间 - 合成: {mix_time:.3f}s")
                
                # 获取并编码音频帧
                if not self.audio_queue.empty():
                    try:
                        item = self.audio_queue.get_nowait()
                        if isinstance(item, tuple) and len(item) == 2:
                            timestamp, audio_data = item
                            audio_array = np.frombuffer(audio_data, dtype=np.int16)
                            
                            if self.start_time is None:
                                if self.first_audio_timestamp is None:
                                    self.first_audio_timestamp = timestamp
                                if self.first_video_timestamp is not None:
                                    self.start_time = min(self.first_video_timestamp, self.first_audio_timestamp)
                                    self.audio_pts_offset = 0
                            
                            # 计算音频帧的PTS
                            audio_time = (timestamp - (self.start_time if self.start_time else self.first_audio_timestamp))
                            audio_pts = int(audio_time * 44100) + self.audio_pts_offset
                            
                            # 确保音频数组形状为 (1, N)
                            audio_array_reshaped = audio_array.reshape(1, -1)
                            start_time = time.time()
                            # 将原始数据放入编码队列，而不是AudioFrame对象
                            samples = audio_array_reshaped.shape[1]
                            try:
                                if self.encoded_audio_queue.qsize() < self.queue_size:
                                    self.encoded_audio_queue.put_nowait((audio_pts, audio_array_reshaped, samples))
                                    self.audio_pts_offset += samples
                                else:
                                    logging.warning("音频编码队列已满，丢弃数据")
                            except Exception as e:
                                logging.warning(f"音频编码队列放入失败: {e}")
                            audio_process_time = time.time() - start_time
                            if count== 50:
                                logging.info(f"音频处理时间: {audio_process_time:.3f}s")
                        else:
                            logging.warning(f"无效的音频数据格式: {type(item)}")
                    except Exception as e:
                        logging.error(f"音频处理错误: {e}")
                count +=1
                if count==50:
                    # 记录队列状态以便调试
                    logging.info(f"队列状态 - 背景视频: {self.bg_queue.qsize()}, PIP: {self.pip_queue.qsize()}, 音频: {self.audio_queue.qsize()}")
                
                # 如果没有视频数据需要处理，但有音频数据，仍然处理音频
                if not self.audio_queue.empty():
                    continue
                
                # 如果没有视频数据需要处理，但有音频数据，仍然处理音频
                if self.bg_queue.empty() and self.pip_queue.empty() and self.audio_queue.empty():
                    time.sleep(0.01)  # 短暂睡眠以降低CPU使用率
        
        except Exception as e:
            logging.error(f"视频合成错误: {e}")
        finally:
            self.close()

    def close(self):
        """关闭资源并完成写入"""
        # 不在此关闭容器和流，编码和文件写入将在单独的进程中处理
        self.running = False

def video_mixer_process(bg_queue, pip_queue, audio_queue, encoded_video_queue, encoded_audio_queue, stop_event):
    """多进程入口函数"""
    mixer = VideoMixer(bg_queue, pip_queue, audio_queue, encoded_video_queue, encoded_audio_queue)
    mixer.run(stop_event)

def encoder_process(encoded_video_queue, encoded_audio_queue, output_file, stop_event):
    """编码和文件写入进程"""
    container = av.open(output_file, mode='w')
    
    # 视频流配置
    video_stream = container.add_stream('libx264', rate=30)
    video_stream.width = 1280
    video_stream.height = 720
    video_stream.pix_fmt = 'yuv420p'
    video_stream.time_base = Fraction(1, 30)
    # 使用更快的编码预设以提高处理速度
    video_stream.options = {'preset': 'ultrafast', 'crf': '23'}
    
    # 音频流配置
    audio_stream = container.add_stream('aac', rate=44100)
    audio_stream.layout = 'mono'
    
    while not stop_event.is_set():
        processed_something = False
        
        if not encoded_video_queue.empty():
            try:
                video_pts, mixed_frame = encoded_video_queue.get(timeout=0.1)
                start_time = time.time()
                video_frame = av.VideoFrame.from_ndarray(mixed_frame, format='bgr24')
                video_frame.pts = video_pts
                video_frame.time_base = Fraction(1, 30)
                for packet in video_stream.encode(video_frame):
                    container.mux(packet)
                encode_time = time.time() - start_time
                if encode_time > 0.033:  # 超过每帧预算时间则记录警告
                    logging.warning(f"视频编码时间超出预算: {encode_time:.3f}s (目标 < 0.033s)")
                else:
                    logging.info(f"视频编码时间: {encode_time:.3f}s")
                processed_something = True
            except Exception as e:
                logging.error(f"视频编码错误: {e}")
                
        if not encoded_audio_queue.empty():
            try:
                audio_pts, audio_array_reshaped, samples = encoded_audio_queue.get(timeout=0.1)
                audio_frame = av.AudioFrame.from_ndarray(
                    audio_array_reshaped,
                    format='s16',
                    layout='mono'
                )
                audio_frame.pts = audio_pts
                audio_frame.time_base = Fraction(1, 44100)
                audio_frame.sample_rate = 44100
                for packet in audio_stream.encode(audio_frame):
                    container.mux(packet)
                processed_something = True
            except Exception as e:
                logging.error(f"音频编码错误: {e}")
                
        if not processed_something:
            time.sleep(0.01)  # 短暂睡眠以降低CPU使用率
                
    # 刷新编码器缓冲区
    for packet in video_stream.encode(None):
        container.mux(packet)
    for packet in audio_stream.encode(None):
        container.mux(packet)
    container.close()
    logging.info(f"视频文件已保存: {output_file}")

if __name__ == "__main__":
    # 测试代码
    import multiprocessing as mp
    
    bg_queue = mp.Queue()
    pip_queue = mp.Queue()
    audio_queue = mp.Queue()
    stop_event = mp.Event()
    
    try:
        p = mp.Process(
            target=video_mixer_process,
            args=(bg_queue, pip_queue, audio_queue, stop_event),
            name="VideoMixer-Process"
        )
        p.start()
        print("测试视频合成，按Ctrl+C停止...")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        stop_event.set()
        p.join()
