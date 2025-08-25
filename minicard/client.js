var pc = null;
var screenStream = null;
var recorder = null;
var recordedChunks = [];

function negotiate() {
    pc.addTransceiver('video', { direction: 'recvonly' });
    pc.addTransceiver('audio', { direction: 'recvonly' });
    return pc.createOffer().then((offer) => {
        return pc.setLocalDescription(offer);
    }).then(() => {
        // wait for ICE gathering to complete
        return new Promise((resolve) => {
            if (pc.iceGatheringState === 'complete') {
                resolve();
            } else {
                const checkState = () => {
                    if (pc.iceGatheringState === 'complete') {
                        pc.removeEventListener('icegatheringstatechange', checkState);
                        resolve();
                    }
                };
                pc.addEventListener('icegatheringstatechange', checkState);
            }
        });
    }).then(() => {
        var offer = pc.localDescription;
        return fetch('/offer', {
            body: JSON.stringify({
                sdp: offer.sdp,
                type: offer.type,
            }),
            headers: {
                'Content-Type': 'application/json'
            },
            method: 'POST'
        });
    }).then((response) => {
        return response.json();
    }).then((answer) => {
        return pc.setRemoteDescription(answer);
    }).catch((e) => {
        alert(e);
    });
}

function start() {
    var config = {
        sdpSemantics: 'unified-plan'
    };

    if (document.getElementById('use-stun').checked) {
        config.iceServers = [{ urls: ['stun:stun.l.google.com:19302'] }];
    }

    pc = new RTCPeerConnection(config);

    // connect audio / video
    pc.addEventListener('track', (evt) => {
        if (evt.track.kind == 'video') {
            document.getElementById('webcam').srcObject = evt.streams[0];
        } else {
            document.getElementById('audio').srcObject = evt.streams[0];
        }
    });

    document.getElementById('start').style.display = 'none';
    document.getElementById('record').style.display = 'inline-block';
    negotiate();
    document.getElementById('stop').style.display = 'inline-block';
}

function stop() {
    document.getElementById('stop').style.display = 'none';
    document.getElementById('record').style.display = 'none';
    if (recorder && recorder.state === 'recording') {
        recorder.stop();
        document.getElementById('stop-record').style.display = 'none';
        document.getElementById('status').textContent = '录制已停止';
    }
    // close peer connection
    setTimeout(() => {
        pc.close();
    }, 500);
}

function selectScreen() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
        alert('您的浏览器不支持屏幕共享功能。请使用支持 getDisplayMedia 的浏览器，如 Chrome 或 Edge，并确保在 HTTPS 环境下操作。');
        document.getElementById('screen-status').textContent = '浏览器不支持屏幕共享';
        return;
    }
    
    navigator.mediaDevices.getDisplayMedia({ video: true, audio: true })
        .then(stream => {
            screenStream = stream;
            document.getElementById('video').srcObject = stream;
            document.getElementById('screen-status').textContent = '已选择录制区域';
            stream.getVideoTracks()[0].onended = function () {
                document.getElementById('screen-status').textContent = '屏幕共享已结束';
                document.getElementById('video').srcObject = null;
                screenStream = null;
            };
            // 如果有音频轨道，也处理其结束事件
            if (stream.getAudioTracks().length > 0) {
                stream.getAudioTracks()[0].onended = function () {
                    document.getElementById('screen-status').textContent = '屏幕共享音频已结束';
                };
            }
        })
        .catch(err => {
            console.error('选择屏幕失败:', err);
            document.getElementById('screen-status').textContent = '选择录制区域失败: ' + err.message;
            let errorMessage = '无法选择屏幕: ' + err.message + '\n请确保您已授予屏幕共享权限，并在浏览器设置中允许屏幕共享。';
            if (err.name === 'NotAllowedError') {
                errorMessage += '\n也请检查是否在 HTTPS 环境下操作，因为屏幕共享通常需要安全连接。';
            } else if (err.name === 'NotSupportedError') {
                errorMessage += '\n您的浏览器可能不支持屏幕共享功能，请尝试使用最新版本的 Chrome 或 Edge。';
            }
            alert(errorMessage);
        });
}

function startRecording() {
    if (!screenStream) {
        alert('请先选择要录制的屏幕或窗口');
        return;
    }

    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    const videoEl = document.getElementById('video');
    const webcamEl = document.getElementById('webcam');

    canvas.width = videoEl.videoWidth || 1280;
    canvas.height = videoEl.videoHeight || 720;

    function draw() {
        if (videoEl.srcObject) {
            ctx.drawImage(videoEl, 0, 0, canvas.width, canvas.height);
        }
        if (webcamEl.srcObject) {
            const webcamWidth = canvas.width * 0.2;
            const webcamHeight = webcamWidth * (webcamEl.videoHeight / webcamEl.videoWidth);
            const x = canvas.width - webcamWidth - 10;
            const y = canvas.height - webcamHeight - 10;
            ctx.drawImage(webcamEl, x, y, webcamWidth, webcamHeight);
        }
        requestAnimationFrame(draw);
    }

    draw();

    const combinedStream = canvas.captureStream(30); // 30 fps
    
    // 只添加服务端传来的音频轨道
    const audioStream = document.getElementById('audio').srcObject;
    if (audioStream) {
        audioStream.getTracks().forEach(track => {
            combinedStream.addTrack(track);
            console.log('已添加服务端音频轨道');
        });
    } else {
        console.log('服务端无音频轨道');
        alert('警告：服务端没有音频轨道，录制的视频将没有声音。');
    }

    recorder = new MediaRecorder(combinedStream, { mimeType: 'video/webm;codecs=vp9,opus' });
    recordedChunks = [];

    recorder.ondataavailable = event => {
        if (event.data.size > 0) {
            recordedChunks.push(event.data);
        }
    };

    recorder.onstop = () => {
        const blob = new Blob(recordedChunks, { type: 'video/webm' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'recorded-video.webm';
        a.click();
        URL.revokeObjectURL(url);
        document.getElementById('status').textContent = '录制完成，视频已下载';
    };

    recorder.start();
    document.getElementById('record').style.display = 'none';
    document.getElementById('stop-record').style.display = 'inline-block';
    document.getElementById('status').textContent = '正在录制中...';
}

function stopRecording() {
    if (recorder) {
        recorder.stop();
        document.getElementById('stop-record').style.display = 'none';
        document.getElementById('status').textContent = '录制已停止，正在处理视频...';
    }
}
