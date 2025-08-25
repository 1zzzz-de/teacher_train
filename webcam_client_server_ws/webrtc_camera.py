import asyncio
import cv2
import numpy as np
from aiortc import RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
from aiortc.contrib.media import MediaBlackhole, MediaPlayer, MediaRecorder
import websockets
import json
import mediapipe as mp

# 初始化 MediaPipe 自拍分割模型
mp_selfie_segmentation = mp.solutions.selfie_segmentation
selfie_segmentation = mp_selfie_segmentation.SelfieSegmentation(model_selection=1)

# 打开摄像头，尝试使用索引 1（根据用户反馈）
camera_index = 1
cap = cv2.VideoCapture(camera_index)

if not cap.isOpened():
    print(f"无法打开摄像头索引 {camera_index}，尝试索引 0")
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("无法打开摄像头")
        exit()

print("摄像头已打开，开始处理视频流...")

# 获取摄像头分辨率
width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
fps = int(cap.get(cv2.CAP_PROP_FPS))

print(f"摄像头分辨率: {width}x{height}, FPS: {fps}")

# WebRTC 点对点连接
pcs = set()

class CustomVideoStreamTrack(VideoStreamTrack):
    def __init__(self):
        super().__init__()
        self.cap = cap

    async def recv(self):
        frame = self.cap.read()[1]
        if frame is None:
            print("无法读取视频帧")
            raise MediaStreamError

        print("读取视频帧成功，处理中...")
        # 转换颜色空间 BGR 到 RGB
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        
        # 处理视频帧，进行人像抠图
        results = selfie_segmentation.process(frame_rgb)
        
        # 获取分割掩码
        mask = results.segmentation_mask
        
        # 创建背景（这里设置为黑色）
        background = np.zeros(frame.shape, dtype=np.uint8)
        
        # 将掩码应用到原图，提取人像
        condition = mask > 0.5
        condition = np.stack((condition,)*3, axis=-1)
        processed_frame = np.where(condition, frame, background)
        
        # 转换为 YUV 格式（WebRTC 期望的格式）
        yuv_frame = cv2.cvtColor(processed_frame, cv2.COLOR_BGR2YUV_I420)
        
        print("视频帧处理完成，发送中...")
        return yuv_frame

async def handle_connection(websocket, path):
    print("PC 端已连接")
    pc = RTCPeerConnection()
    pcs.add(pc)

    @pc.on("track")
    def on_track(track):
        print(f"收到轨道: {track.kind}")
        if track.kind == "video":
            # 可以在这里处理接收到的视频流，但摄像头端主要是发送端
            pass

    @pc.on("datachannel")
    def on_datachannel(channel):
        print("收到数据通道")
        @channel.on("message")
        def on_message(message):
            print(f"收到数据通道消息: {message}")

    @pc.on("icecandidate")
    def on_icecandidate(candidate):
        if candidate:
            print("发送 ICE Candidate 到 PC 端")
            print(f"Candidate details: {candidate.candidate}, sdpMid: {candidate.sdpMid}, sdpMLineIndex: {candidate.sdpMLineIndex}")
            # 确保与 PC 端格式一致
            candidate_data = {
                "candidate": candidate.candidate,
                "sdpMid": candidate.sdpMid if candidate.sdpMid else "",
                "sdpMLineIndex": candidate.sdpMLineIndex if candidate.sdpMLineIndex is not None else 0
            }
            asyncio.ensure_future(websocket.send(json.dumps({
                "type": "candidate",
                "candidate": candidate_data
            })))

    # 添加自定义视频流轨道
    video_track = CustomVideoStreamTrack()
    pc.addTrack(video_track)
    print("已添加视频轨道")

    # 处理信令
    async for message in websocket:
        data = json.loads(message)
        if data["type"] == "offer":
            print("收到 PC 端 Offer")
            try:
                print("设置远程描述...")
                await pc.setRemoteDescription(RTCSessionDescription(sdp=data["sdp"], type=data["type"]))
                print("设置远程描述完成")
                answer = await pc.createAnswer()
                if answer:
                    print("创建 Answer 完成")
                    try:
                        print("尝试设置本地描述...")
                        # 确保 answer 对象有效
                        if not hasattr(answer, 'sdp') or not answer.sdp:
                            print("Answer 对象无效，SDP 为空")
                            raise ValueError("Answer SDP 为空")
                        # 打印 SDP 内容以便检查
                        print(f"设置本地描述前的 Answer SDP: {answer.sdp[:200]}...")  # 仅显示部分 SDP
                        await pc.setLocalDescription(answer)
                        print("设置本地描述完成")
                        if pc.localDescription:
                            print(f"本地描述 SDP: {pc.localDescription.sdp[:200]}...")  # 仅显示部分 SDP
                            await websocket.send(json.dumps({
                                "type": "answer",
                                "sdp": pc.localDescription.sdp
                            }))
                            print("发送 Answer 到 PC 端")
                        else:
                            print("本地描述设置失败，无法发送 Answer")
                            raise ValueError("本地描述设置失败")
                    except Exception as set_err:
                        print(f"设置本地描述时出错: {set_err}")
                        # 尝试手动检查 answer 对象并发送 SDP
                        if hasattr(answer, 'sdp') and answer.sdp:
                            print(f"Answer SDP: {answer.sdp[:100]}...")  # 仅显示部分 SDP 以避免日志过长
                            await websocket.send(json.dumps({
                                "type": "answer",
                                "sdp": answer.sdp
                            }))
                            print("手动发送 Answer SDP")
                        else:
                            print("Answer 对象无效或 SDP 为空，无法发送")
                            # 额外日志以帮助诊断问题
                            print(f"Answer 对象详情: {answer}")
                            if hasattr(answer, 'type'):
                                print(f"Answer 类型: {answer.type}")
                            if hasattr(answer, 'sdp'):
                                print(f"Answer SDP 内容: {answer.sdp}")
                            else:
                                print("Answer 对象缺少 SDP 属性")
                else:
                    print("创建 Answer 失败")
            except Exception as e:
                print(f"处理 Offer 时出错: {e}")
        elif data["type"] == "candidate":
            print("收到 PC 端 ICE Candidate")
            candidate_data = data["candidate"]
            # 转换为 aiortc 期望的 ICE Candidate 对象
            try:
                from aiortc.rtcicetransport import RTCIceCandidate
                candidate_str = candidate_data.get('candidate', '')
                sdp_mid = candidate_data.get('sdpMid', '')
                sdp_mline_index = candidate_data.get('sdpMLineIndex', 0)
                if candidate_str:
                    # 尝试最简配置初始化 ICE Candidate
                    try:
                        # 由于参数可能不匹配，尝试最基本的方式
                        candidate_obj = RTCIceCandidate(
                            sdpMid=sdp_mid,
                            sdpMLineIndex=sdp_mline_index
                        )
                        # 手动设置 candidate 字符串
                        if hasattr(candidate_obj, '_candidate'):
                            candidate_obj._candidate = candidate_str
                        await pc.addIceCandidate(candidate_obj)
                        print("成功添加 ICE Candidate")
                    except Exception as inner_e:
                        print(f"初始化 ICE Candidate 时出错: {inner_e}")
                        # 如果失败，尝试其他可能的参数组合
                        try:
                            candidate_obj = RTCIceCandidate(
                                foundation='0',
                                component=1,
                                protocol='udp',
                                priority=0,
                                ip='0.0.0.0',
                                port=0,
                                type='host',
                                sdpMid=sdp_mid,
                                sdpMLineIndex=sdp_mline_index
                            )
                            if hasattr(candidate_obj, '_candidate'):
                                candidate_obj._candidate = candidate_str
                            await pc.addIceCandidate(candidate_obj)
                            print("成功添加 ICE Candidate（备用方式）")
                        except Exception as inner_e2:
                            print(f"备用初始化 ICE Candidate 时出错: {inner_e2}")
                else:
                    print("ICE Candidate 数据不完整，跳过添加")
            except Exception as e:
                print(f"处理 ICE Candidate 时出错: {e}")

    print("PC 端断开连接")
    pcs.discard(pc)
    await pc.close()

# 启动 WebSocket 服务器
start_server = websockets.serve(handle_connection, "0.0.0.0", 3000)

print("信令服务器已启动，监听端口 3000")
print("请在 PC 端连接到 ws://<摄像头端IP>:3000 进行 WebRTC 连接")

# 运行事件循环
asyncio.get_event_loop().run_until_complete(start_server)
asyncio.get_event_loop().run_forever()

# 程序结束时释放资源
try:
    cap.release()
    print("程序结束")
except KeyboardInterrupt:
    cap.release()
    print("程序结束")
