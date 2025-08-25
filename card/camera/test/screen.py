import cv2
import av
import numpy as np
import time
import os
import logging
from multiprocessing.queues import Empty
logging.basicConfig(level=logging.INFO, format='%(processName)s: %(message)s')
from concurrent.futures import ThreadPoolExecutor
import fractions 
out = None
sct = None
import mediapipe as mp
# MediaPipe 初始化

def main(queue, stop_event):
    mp_selfie_segmentation = mp.solutions.selfie_segmentation
    segmentation = mp_selfie_segmentation.SelfieSegmentation(model_selection=0)
    pip_size = (320, 240)
    futures = []
    try:
        cap = cv2.VideoCapture("/dev/video1")
        executor = ThreadPoolExecutor(max_workers=1)

        frame_count = 0
        saved_count = 0
        start_time = time.time()
        pip_w, pip_h = pip_size
        alpha = None
        # 预分配背景帧缓冲区
        background_frame = None

        while not stop_event.is_set():
            t_frame_start = time.time()
            try:
                t_read_screenque = time.time()
                screen_frame = queue.get(timeout=0.1)
                frame_pts = 0  # 默认值
                frame_timebase = 1/30  # 默认帧率
                logging.info(f"read screen queue time: {(time.time() - t_read_screenque) * 1000:.2f} ms")
                if screen_frame is None:
                    time.sleep(0.01)
                    continue
            except Empty:
                time.sleep(0.01)
                continue

            t_read_camera = time.time()
            ret, frame = cap.read()
            if not ret:
                print("无法读取视频帧")
                return None
            logging.info(f"read from camera time: {(time.time() - t_read_camera) * 1000:.2f} ms")
            frame_count += 1
            # print(frame.shape[1], frame.shape[0])

            # if frame_count == 1:
            #     cv2.imwrite("init_frame.jpg", frame)

            # # 降低处理分辨率
            # t_downscale = time.time()
            # frame = cv2.resize(frame, (320, 240))
            # logging.info(f"downscale time: {(time.time() - t_downscale) * 1000:.2f} ms")
            # if frame_count == 1:
            #     cv2.imwrite("downscale_frame.jpg", frame)

            frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


            t_segment_time = time.time()
            results = segmentation.process(frame_rgb)
            logging.info(f"segment  time: {(time.time() - t_segment_time) * 1000:.2f} ms")

            t_mask_time = time.time()
            mask = (results.segmentation_mask > 0.5).astype(np.uint8)
            logging.info(f"get mask  time: {(time.time() - t_mask_time) * 1000:.2f} ms")


            if mask.shape[:2] != frame.shape[:2]:
                t_resize = time.time()
                mask = cv2.resize(mask, (frame.shape[1], frame.shape[0]), interpolation=cv2.INTER_NEAREST)
                logging.info(f"resize mask  time: {(time.time() - t_resize) * 1000:.2f} ms")
            
            t_transparent_bg = time.time()
            frame_with_transparent_bg = cv2.cvtColor(frame, cv2.COLOR_BGR2BGRA)
            logging.info(f"get bgra frame time: {(time.time() - t_transparent_bg) * 1000:.2f} ms")

            t_mask_bgra = time.time()
            # frame_with_transparent_bg[mask == 0] = [0, 0, 0, 0]    #这么操作特别耗时，40ms左右
            # fg_bgra = frame_with_transparent_bg
            # 向量化掩码应用
            mask_4d = mask[:, :, np.newaxis]
            frame_with_transparent_bg *= mask_4d  #耗时6ms
            fg_bgra = frame_with_transparent_bg
            logging.info(f"t_mask_bgra  time: {(time.time() - t_mask_bgra) * 1000:.2f} ms")

            if fg_bgra.shape[:2] != (pip_h, pip_w):
                t_resize = time.time()
                fg_bgra = cv2.resize(fg_bgra, (pip_w, pip_h))
                alpha = fg_bgra[:, :, 3] / 255.0
                alpha = alpha[..., np.newaxis]
                logging.info(f"Resize time: {(time.time() - t_resize) * 1000:.2f} ms")
            elif alpha is None or alpha.shape[:2] != fg_bgra.shape[:2]:
                alpha = fg_bgra[:, :, 3] / 255.0
                alpha = alpha[..., np.newaxis]

            height, width = screen_frame.shape[:2]
            # 仅刷新 PIP 区域
            t_pip_start = time.time()
            pip_x, pip_y = width - pip_w - 10, height - pip_h - 10
            pip_region = screen_frame[pip_y:pip_y + pip_h, pip_x:pip_x + pip_w, :3]
            fg_rgb = fg_bgra[:, :, :3]
            pip_region[...] = (fg_rgb * alpha + pip_region * (1 - alpha)).astype(np.uint8)
            logging.info(f"PIP blending time: {(time.time() - t_pip_start) * 1000:.2f} ms") #10ms

            t_cvt = time.time()
            frame_bgr = cv2.cvtColor(screen_frame, cv2.COLOR_BGRA2BGR)
            logging.info(f"Color conversion time: {(time.time() - t_cvt) * 1000:.2f} ms")
            

            if frame_count == 1:
                cv2.imwrite("test_frame.jpg", frame_bgr)
                logging.info("Saved first frame as test_frame.jpg")

            if frame_count % 10 == 0:
                t_show = time.time()
                cv2.imshow("Recording with PIP", frame_bgr)
                logging.info(f"img show time: {(time.time() - t_show) * 1000:.2f} ms")

            # futures.append(executor.submit(media_saver.write_video_frame, frame_bgr))
            #logging.info(f"Write submission time: {(time.time() - t_write) * 1000:.2f} ms")

            if cv2.waitKey(1) & 0xFF == ord('q'):
            if cv2.waitKey(1) & 0xFF == ord('q'):
                stop_event.set()

            logging.info(f"one frame time: {(time.time() - t_frame_start) * 1000:.2f} ms")

        logging.info("Processing remaining frames in queue...")
        while not queue.empty():
            try:
                fg_bgra = queue.get_nowait()
                if fg_bgra.shape[:2] != (pip_h, pip_w):
                    fg_bgra = cv2.resize(fg_bgra, (pip_w, pip_h))
                    alpha = fg_bgra[:, :, 3] / 255.0
                    alpha = alpha[..., np.newaxis]
                pip_region = screen_frame[pip_y:pip_y + pip_h, pip_x:pip_x + pip_w, :3]
                pip_region[...] = (fg_bgra[:, :, :3] * alpha + pip_region * (1 - alpha)).astype(np.uint8)
                frame_bgr = cv2.cvtColor(screen_frame, cv2.COLOR_BGRA2BGR)

                # futures.append(executor.submit(media_saver.write_video_frame, frame_bgr))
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
        # audio_thread.join(timeout=10)
        # if audio_thread.is_alive():
        #     logging.warning("音频线程未在超时时间内停止")
        # logging.info("Stopping screen process...")
        # if media_saver:
        #     media_saver.close()
        if sct is not None:
            sct.close()
        logging.info("Screen process resources released")
