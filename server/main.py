import multiprocessing
import time
import logging
import signal
import sys
from testwebrtc import run_server
from screen import main as screen_main
import os

logging.basicConfig(level=logging.INFO, format='%(processName)s: %(message)s')

def signal_handler(sig, frame, stop_event):
    logging.info("Shutdown signal received in main process")
    stop_event.set()  # 通知子进程停止

def run_webrtc_process(frame_queue, audio_queue, stop_event):
    try:
        import asyncio
        asyncio.run(run_server(frame_queue, audio_queue, stop_event))  # 传递 stop_event
    except Exception as e:
        logging.error(f"WebRTC process failed: {e}")
        raise

def run_screen_process(frame_queue, audio_queue, stop_event):
    try:
        screen_main(frame_queue, audio_queue, stop_event)  # 传递 stop_event
    except Exception as e:
        logging.error(f"screen process failed: {e}")
        raise

if __name__ == "__main__":
    # 创建停止事件
    stop_event = multiprocessing.Event()

    # 注册信号处理器
    signal.signal(signal.SIGINT, lambda sig, frame: signal_handler(sig, frame, stop_event))
    signal.signal(signal.SIGTERM, lambda sig, frame: signal_handler(sig, frame, stop_event))

    # 创建共享队列
    frame_queue = multiprocessing.Queue(maxsize=100)
    audio_queue = multiprocessing.Queue(maxsize=100)
    # 启动子进程
    webrtc_proc = multiprocessing.Process(
        target=run_webrtc_process,
        args=(frame_queue, audio_queue, stop_event),
        name="WebRTC-Process"
    )
    screen_proc = multiprocessing.Process(
        target=run_screen_process,
        args=(frame_queue, audio_queue, stop_event),
        name="screen-Process"
    )

    webrtc_proc.start()
    screen_proc.start()
    logging.info("Started both processes")

    try:
        while True:
            time.sleep(0.01)
            if not webrtc_proc.is_alive() or not screen_proc.is_alive():
                logging.error("One of the processes died")
                stop_event.set()  # 通知其他进程停止
                break
    except Exception as e:
        logging.error(f"Main process exception: {e}")
        stop_event.set()  # 异常时通知子进程停止
    finally:
        logging.info("Notifying subprocesses to stop...")
        stop_event.set()  # 确保子进程收到停止信号
        
        # 等待子进程退出
        webrtc_proc.join(timeout=10.0)
        screen_proc.join(timeout=10.0)
        
        # 检查是否仍存活，若是则强制终止
        if webrtc_proc.is_alive():
            logging.warning("WebRTC process still alive, terminating...")
            webrtc_proc.terminate()
            webrtc_proc.join(timeout=2.0)
            if webrtc_proc.is_alive():
                webrtc_proc.kill()
        if screen_proc.is_alive():
            logging.warning("Screen process still alive, terminating...")
            screen_proc.terminate()
            screen_proc.join(timeout=2.0)
            if screen_proc.is_alive():
                screen_proc.kill()
        
        logging.info("Shutdown complete")
        if os.path.exists("output_pip.mp4"):
            logging.info(f"Output file size: {os.path.getsize('output_pip.mp4')} bytes")
        else:
            logging.error("Output file not found")