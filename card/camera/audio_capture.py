import pyaudio
import numpy as np
import time
import logging
from multiprocessing import Event, Queue

logging.basicConfig(level=logging.INFO, format='%(processName)s: %(message)s')

class AudioCapture:
    def __init__(self, output_queue, stop_event, device_name, start_signal):
        self.output_queue = output_queue
        self.stop_event = stop_event
        self.device_name = device_name
        self.start_signal = start_signal
        self.p = None
        self.stream = None
        self.CHUNK = 1024
        self.FORMAT = pyaudio.paInt16
        self.CHANNELS = 1
        self.RATE = 44100

    def initialize(self):
        """初始化音频采集"""
        self.p = pyaudio.PyAudio()
        device_index = None
        for i in range(self.p.get_device_count()):
            dev = self.p.get_device_info_by_index(i)
            if self.device_name in dev['name']:
                device_index = i
                break
        
        if device_index is None:
            logging.error(f"未找到设备: {self.device_name}")
            return False
            
        self.stream = self.p.open(format=self.FORMAT,
                                channels=self.CHANNELS,
                                rate=self.RATE,
                                input=True,
                                input_device_index=device_index,
                                frames_per_buffer=self.CHUNK)
        return True

    def run(self):
        """主处理循环"""
        logging.info("等待启动信号...")
        self.start_signal.wait()
        logging.info("收到启动信号，开始音频采集")
        if not self.initialize():
            return
        try:
            while not self.stop_event.is_set():
                data = self.stream.read(self.CHUNK, exception_on_overflow=False)
                timestamp = time.time()
                try:
                    self.output_queue.put_nowait((timestamp, data))
                except Exception as e:
                    logging.warning(f"音频队列放入失败: {e}")
                
        except Exception as e:
            logging.error(f"音频采集错误: {e}")
        finally:
            self.release()

    def release(self):
        """释放资源"""
        if self.stream:
            self.stream.stop_stream()
            self.stream.close()
        if self.p:
            self.p.terminate()
        logging.info("音频采集停止")

def audio_capture_process(output_queue, stop_event, device_name, start_signal):
    """多进程入口函数"""
    capture = AudioCapture(output_queue, stop_event, device_name, start_signal)
    capture.run()

if __name__ == "__main__":
    # 测试代码
    import multiprocessing as mp
    output_queue = mp.Queue()
    stop_event = mp.Event()
    start_signal = mp.Event()
    
    try:
        p = mp.Process(
            target=audio_capture_process,
            args=(output_queue, stop_event, "USB Composite Device", start_signal),
            name="Audio-Capture"
        )
        p.start()
        print("测试音频采集，按Ctrl+C停止...")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        stop_event.set()
        p.join()
