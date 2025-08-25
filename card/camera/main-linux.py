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

# 配置日志（保持不变）
def setup_logging():
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)
    formatter = logging.Formatter(
        '%(asctime)s - %(processName)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    file_handler = logging.handlers.TimedRotatingFileHandler(
        'app.log', when='midnight', backupCount=7
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(console_handler)
    logger.addHandler(file_handler)

setup_logging()

# 全局 async_wrapper 函数
def async_wrapper(target, args):
    """运行异步目标函数的包装器"""
    import asyncio
    asyncio.run(target(*args))

class ProcessManager:
    """管理所有子进程的生命周期"""
    def __init__(self):
        self.stop_event = multiprocessing.Event()
        self.processes: List[multiprocessing.Process] = []
        
    def add_process(self, target, args, name, is_async=False):
        """添加并启动一个新进程"""
        if is_async:
            proc = multiprocessing.Process(
                target=async_wrapper,
                args=(target, args),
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
        for proc in self.processes:
            if proc.is_alive():
                proc.join(timeout=2.0)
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
        signal.signal(signal.SIGINT, lambda s,f: signal_handler(manager, s, f))
        signal.signal(signal.SIGTERM, lambda s,f: signal_handler(manager, s, f))
        camera_queue = multiprocessing.Queue(maxsize=50)
        audio_queue = multiprocessing.Queue(maxsize=50)
        bg_video_queue = multiprocessing.Queue(maxsize=50)
        encoded_video_queue = multiprocessing.Queue(maxsize=50)
        encoded_audio_queue = multiprocessing.Queue(maxsize=100)
        start_signal = multiprocessing.Event()
        manager.add_process(
            target=run_server,
            args=(bg_video_queue, manager.stop_event, start_signal),
            name="WebRTC-Server",
            is_async=True
        )
        manager.add_process(
            target=camera_process,
            args=(camera_queue, manager.stop_event, start_signal),
            name="Camera-Process"
        )
        manager.add_process(
            target=audio_capture_process,
            args=(audio_queue, manager.stop_event, "USB Composite Device", start_signal),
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
        while not manager.stop_event.is_set():
            time.sleep(1)
            dead_procs = [p for p in manager.processes if not p.is_alive()]
            if dead_procs:
                logging.error(f"Processes died: {[p.name for p in dead_procs]}")
                break
    except Exception as e:
        logging.critical(f"Main process failed: {e}", exc_info=True)
    finally:
        manager.shutdown()
        logging.info("Checking for output files is handled by VideoMixer process.")

if __name__ == "__main__":
    multiprocessing.set_start_method('spawn', force=True)
    main()