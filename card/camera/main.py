import multiprocessing
import time
import logging
import logging.handlers
import signal
import sys
import os
import asyncio
from typing import List
from testwebrtc import run_server
from camera_processor import camera_process
from audio_capture import audio_capture_process
from video_mixer import video_mixer_process, encoder_process

# 配置日志
def setup_logging():
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)
    
    formatter = logging.Formatter(
        '%(asctime)s - %(processName)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # 控制台处理器
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    
    # 文件处理器(每天轮换，保留7天)
    file_handler = logging.handlers.TimedRotatingFileHandler(
        'app.log', when='midnight', backupCount=7
    )
    file_handler.setFormatter(formatter)
    
    logger.addHandler(console_handler)
    logger.addHandler(file_handler)

setup_logging()

class ProcessManager:
    """管理所有子进程的生命周期"""
    def __init__(self):
        self.stop_event = multiprocessing.Event()
        self.processes: List[multiprocessing.Process] = []
        
    def add_process(self, target, args, name, is_async=False):
        """添加并启动一个新进程"""
        if is_async:
            # 处理异步协程
            def async_wrapper():
                asyncio.run(target(*args))
            
            proc = multiprocessing.Process(
                target=async_wrapper,
                name=name,
                daemon=True
            )
        else:
            proc = multiprocessing.Process(
                target=target,
                args=args,
                name=name,
                daemon=True
            )
            
        proc.start()
        self.processes.append(proc)
        logging.info(f"Started process: {name} (PID: {proc.pid})")
        return proc
        
    def shutdown(self):
        """优雅关闭所有进程"""
        logging.info("Initiating shutdown sequence...")
        self.stop_event.set()
        
        # 先尝试正常关闭
        for proc in self.processes:
            if proc.is_alive():
                proc.join(timeout=2.0)
                
        # 强制终止仍在运行的进程
        for proc in self.processes:
            if proc.is_alive():
                logging.warning(f"Terminating process: {proc.name}")
                proc.terminate()
                proc.join(timeout=1.0)
                if proc.is_alive():
                    logging.error(f"Killing process: {proc.name}")
                    proc.kill()
                    
        logging.info("All processes terminated")

def signal_handler(manager, sig, frame):
    """处理系统信号"""
    sig_name = signal.Signals(sig).name
    logging.warning(f"Received signal: {sig_name}")
    manager.shutdown()
    sys.exit(0)

def main():
    try:
        manager = ProcessManager()
        
        # 注册信号处理器
        signal.signal(signal.SIGINT, lambda s,f: signal_handler(manager, s, f))
        signal.signal(signal.SIGTERM, lambda s,f: signal_handler(manager, s, f))
        
        # 创建共享队列
        camera_queue = multiprocessing.Queue(maxsize=200)
        audio_queue = multiprocessing.Queue(maxsize=200)
        bg_video_queue = multiprocessing.Queue(maxsize=200)
        encoded_video_queue = multiprocessing.Queue(maxsize=200)
        encoded_audio_queue = multiprocessing.Queue(maxsize=500)
        start_signal = multiprocessing.Event()  # 用于同步摄像头和麦克风采集的启动信号
        
        # 启动所有子进程
        manager.add_process(
            target=run_server,
            args=(bg_video_queue, manager.stop_event, start_signal),  # WebRTC直接输出到bg队列，并设置启动信号
            name="WebRTC-Server",
            is_async=True
        )
        manager.add_process(
            target=camera_process,
            args=(camera_queue, manager.stop_event, start_signal),  # 等待启动信号
            name="Camera-Process"
        )
        manager.add_process(
            target=audio_capture_process,
            args=(audio_queue, manager.stop_event, "USB Composite Device", start_signal),  # 等待启动信号
            name="Audio-Capture"
        )
        manager.add_process(
            target=video_mixer_process,
            args=(bg_video_queue, camera_queue, audio_queue, encoded_video_queue, encoded_audio_queue, manager.stop_event),
            name="Video-Mixer"
        )
        manager.add_process(
            target=encoder_process,
            args=(encoded_video_queue, encoded_audio_queue, "output_dynamic.mp4", manager.stop_event),
            name="Encoder-Process"
        )
        
        # 主监控循环
        while not manager.stop_event.is_set():
            time.sleep(1)
            dead_procs = [p for p in manager.processes if not p.is_alive()]
            if dead_procs:
                logging.error(f"Processes died: {[p.name for p in dead_procs]}")
                # 可以考虑重启失败的进程
                for proc in dead_procs:
                    logging.warning(f"Attempting to restart process: {proc.name}")
                    # 这里可以添加重启逻辑，但需要根据具体需求实现
                break
                
    except Exception as e:
        logging.critical(f"Main process failed: {e}", exc_info=True)
    finally:
        manager.shutdown()
        # 由于输出文件名在 video_mixer.py 中动态生成，这里不检查特定文件名
        logging.info("Checking for output files is handled by VideoMixer process.")

if __name__ == "__main__":
    main()
