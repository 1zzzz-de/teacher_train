// WebRTC 摄像头端，用于在 Ubuntu 开发板上处理抠图并发送视频流到 PC 端
const cv2 = require('opencv4nodejs-prebuilt');
const mediapipe = require('@mediapipe/selfie_segmentation');
const np = require('numpy');
const WebSocket = require('ws');
const http = require('http');
const express = require('express');
const app = express();
const server = http.createServer(app);
const wss = new WebSocket.Server({ server });

// 静态文件服务，用于提供 WebRTC 信令页面
app.use(express.static('public'));

// WebRTC 信令处理
let pcEndConnection = null;

wss.on('connection', (ws) => {
    console.log('PC 端已连接');
    pcEndConnection = ws;

    ws.on('message', (message) => {
        try {
            const data = JSON.parse(message);
            if (data.type === 'offer') {
                console.log('收到 PC 端 Offer');
                handleOffer(data.offer);
            } else if (data.type === 'candidate') {
                console.log('收到 PC 端 ICE Candidate');
                handleCandidate(data.candidate);
            }
        } catch (err) {
            console.error('处理消息时出错:', err);
        }
    });

    ws.on('close', () => {
        console.log('PC 端断开连接');
        pcEndConnection = null;
    });
});

// 打开摄像头
const cap = new cv2.VideoCapture(0);

if (!cap.isOpened()) {
    console.error('无法打开摄像头');
    process.exit(1);
}

console.log('摄像头已打开，开始处理视频流...');

// 获取摄像头分辨率
const width = cap.get(cv2.CAP_PROP_FRAME_WIDTH);
const height = cap.get(cv2.CAP_PROP_FRAME_HEIGHT);
const fps = cap.get(cv2.CAP_PROP_FPS);

console.log(`摄像头分辨率: ${width}x${height}, FPS: ${fps}`);

// 初始化 MediaPipe 自拍分割模型
const selfieSegmentation = new mediapipe.SelfieSegmentation({ locateFile: (file) => {
    return `./node_modules/@mediapipe/selfie_segmentation/${file}`;
}});
selfieSegmentation.setOptions({ modelSelection: 1 });
selfieSegmentation.initialize().then(() => {
    console.log('MediaPipe 自拍分割模型已初始化');
});

// WebRTC 点对点连接
const RTCPeerConnection = require('wrtc').RTCPeerConnection;
const RTCIceCandidate = require('wrtc').RTCIceCandidate;
const RTCSessionDescription = require('wrtc').RTCSessionDescription;

let peerConnection = null;
let dataChannel = null;

function createPeerConnection() {
    const config = {
        iceServers: [
            { urls: 'stun:stun.l.google.com:19302' } // 局域网内可能不需要外部 STUN 服务器
        ]
    };
    peerConnection = new RTCPeerConnection(config);

    peerConnection.onicecandidate = (event) => {
        if (event.candidate) {
            console.log('发送 ICE Candidate 到 PC 端');
            if (pcEndConnection) {
                pcEndConnection.send(JSON.stringify({
                    type: 'candidate',
                    candidate: event.candidate
                }));
            }
        }
    };

    peerConnection.ondatachannel = (event) => {
        dataChannel = event.channel;
        dataChannel.onmessage = (event) => {
            console.log('收到数据通道消息:', event.data);
        };
        dataChannel.onopen = () => {
            console.log('数据通道已打开');
        };
        dataChannel.onclose = () => {
            console.log('数据通道已关闭');
        };
    };

    // 创建视频流轨道
    createVideoStreamTrack();
}

async function createVideoStreamTrack() {
    console.log('创建视频流轨道');
    // 这里我们需要创建一个自定义的视频流
    // 由于 wrtc 不直接支持自定义流，我们需要进一步处理
    // 这是一个简化示例，实际实现可能需要更复杂的流处理
    processVideoStream();
}

async function processVideoStream() {
    while (true) {
        const frame = cap.read();
        if (frame.empty) {
            console.error('无法读取视频帧');
            break;
        }

        // 转换颜色空间 BGR 到 RGB
        const frameRgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB);
        
        // 处理视频帧，进行人像抠图
        const results = await selfieSegmentation.process(frameRgb);
        
        // 获取分割掩码
        const mask = results.segmentationMask;
        
        // 创建背景（这里设置为黑色）
        const background = np.zeros(frame.shape, np.uint8);
        
        // 将掩码应用到原图，提取人像
        const condition = mask.gt(0.5);
        const conditionStacked = np.stack([condition, condition, condition], axis=-1);
        const processedFrame = np.where(conditionStacked, frame, background);
        
        // 将处理后的帧发送到 PC 端
        // 注意：这里需要将帧转换为适合 WebRTC 的格式
        // 这是一个简化示例，实际实现可能需要更复杂的流处理
        console.log('处理并发送视频帧');
        // peerConnection.addStream(processedFrame); // 伪代码，实际需要流转换
        
        await new Promise(resolve => setTimeout(resolve, 1000 / fps));
    }
}

function handleOffer(offer) {
    if (!peerConnection) {
        createPeerConnection();
    }
    peerConnection.setRemoteDescription(new RTCSessionDescription(offer)).then(() => {
        peerConnection.createAnswer().then((answer) => {
            peerConnection.setLocalDescription(answer).then(() => {
                console.log('发送 Answer 到 PC 端');
                if (pcEndConnection) {
                    pcEndConnection.send(JSON.stringify({
                        type: 'answer',
                        answer: answer
                    }));
                }
            });
        });
    });
}

function handleCandidate(candidate) {
    if (peerConnection) {
        peerConnection.addIceCandidate(new RTCIceCandidate(candidate)).catch(err => {
            console.error('添加 ICE Candidate 失败:', err);
        });
    }
}

// 启动服务器
const PORT = 3000;
server.listen(PORT, () => {
    console.log(`信令服务器已启动，监听端口 ${PORT}`);
    console.log(`请在 PC 端访问 http://<摄像头端IP>:${PORT} 进行 WebRTC 连接`);
});

// 程序结束时释放资源
process.on('SIGINT', () => {
    cap.release();
    if (peerConnection) peerConnection.close();
    if (dataChannel) dataChannel.close();
    server.close();
    console.log('程序结束');
    process.exit();
});
