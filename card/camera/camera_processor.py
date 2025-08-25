import cv2
import numpy as np
import time
import logging
from multiprocessing import Event, Queue
import mediapipe as mp

logging.basicConfig(level=logging.INFO, format='%(processName)s: %(message)s')

class CameraProcessor:
    def __init__(self, output_queue, stop_event, start_signal):
        self.output_queue = output_queue
        self.stop_event = stop_event
        self.start_signal = start_signal
        self.cap = None
        self.segmentation = None
        self.pip_size = (320, 240)
        self.count = 0

    def initialize(self, camera_path="/dev/video1"):
        """初始化摄像头和分割模型"""
        self.cap = cv2.VideoCapture(camera_path)
        self.segmentation = mp.solutions.selfie_segmentation.SelfieSegmentation(
            model_selection=1)

    def process_frame(self, frame):
        """处理单帧图像：抠图+透明背景"""
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        results = self.segmentation.process(frame_rgb)
        mask = (results.segmentation_mask > 0.5).astype(np.uint8)
        
        if mask.shape[:2] != frame.shape[:2]:
            mask = cv2.resize(mask, (frame.shape[1], frame.shape[0]), 
                            interpolation=cv2.INTER_NEAREST)
        
        frame_bgra = cv2.cvtColor(frame, cv2.COLOR_BGR2BGRA)
        frame_bgra *= mask[:, :, np.newaxis]
        
        if frame_bgra.shape[:2] != self.pip_size:
            frame_bgra = cv2.resize(frame_bgra, self.pip_size)
            
        self.count +=1
        # 调试输出已移除
        return frame_bgra

    def run(self):
        """主处理循环"""
        logging.info("等待启动信号...")
        self.start_signal.wait()
        logging.info("收到启动信号，开始摄像头处理")
        self.initialize()
        try:
            while not self.stop_event.is_set():
                ret, frame = self.cap.read()
                if not ret:
                    logging.error("无法读取摄像头帧")
                    break
                    
                processed_frame = self.process_frame(frame)
                timestamp = time.time()
                try:
                    self.output_queue.put((timestamp, processed_frame), timeout=0.1)
                except Exception as e:
                    logging.warning(f"摄像头 队列放入失败: {e}")
                
        except Exception as e:
            logging.error(f"摄像头处理错误: {e}")
        finally:
            self.release()

    def release(self):
        """释放资源"""
        if self.cap:
            self.cap.release()
        if self.segmentation:
            self.segmentation.close()
        logging.info("摄像头处理器已关闭")

def camera_process(output_queue, stop_event, start_signal):
    """多进程入口函数"""
    processor = CameraProcessor(output_queue, stop_event, start_signal)
    processor.run()

if __name__ == "__main__":
    # 测试代码
    import multiprocessing as mp
    output_queue = mp.Queue()
    stop_event = mp.Event()
    start_signal = mp.Event()
    
    try:
        p = mp.Process(
            target=camera_process,
            args=(output_queue, stop_event, start_signal),
            name="Camera-Process"
        )
        p.start()
        print("测试摄像头处理，按Ctrl+C停止...")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        stop_event.set()
        p.join()
