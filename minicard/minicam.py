import argparse
import asyncio
import json
import logging
import os
import platform
import ssl
import cv2
import numpy as np
import pyaudio
import wave
from aiohttp import web
from aiortc import RTCPeerConnection, RTCRtpSender, RTCSessionDescription, VideoStreamTrack, AudioStreamTrack
from aiortc.contrib.media import MediaPlayer, MediaRelay
import subprocess

ROOT = os.path.dirname(__file__)

relay = None
webcam = None

def create_local_tracks(play_from, decode):
    global relay, webcam

    if play_from:
        player = MediaPlayer(play_from, decode=decode)
        return player.audio, player.video
    else:
        options = {"framerate": "30", "video_size": "320x240"}
        if relay is None:
            if platform.system() == "Darwin":
                webcam = MediaPlayer(
                    "default:none", format="avfoundation", options=options
                )
            elif platform.system() == "Windows":
                webcam = MediaPlayer(
                    "video=Integrated Camera", format="dshow", options=options
                )
            else:
                webcam = MediaPlayer("/dev/video1", format="v4l2", options=options)
                
                # # 启动 FFmpeg 进程，输出到管道
                # ffmpeg_cmd = [
                #         "ffmpeg",
                #         "-f", "alsa",
                #         "-ac", "1",
                #         "-ar", "44100",
                #         "-i", "hw:2,0",
                #         "-f", "wav",
                #         "-"
                #     ]
                # process = subprocess.Popen(
                #     ffmpeg_cmd,
                #     stdout=subprocess.PIPE,
                #     stderr=subprocess.PIPE,
                #     bufsize=0  # 无缓冲，确保实时性
                # )

                # # 配置 MediaPlayer 读取管道
                # audio = MediaPlayer(
                #     file=process.stdout,
                #     format="wav",
                #     options={"ac": "1", "ar": "44100"}
                # )
                # FFmpeg 命令，使用 Opus 编码
            ffmpeg_cmd = [
                "ffmpeg",
                "-f", "alsa",
                "-ac", "1",
                "-ar", "48000",  # Opus 推荐 48kHz
                "-i", "hw:2,0",
                "-c:a", "libopus",
                "-b:a", "64k",  # 64kbps 适合实时
                "-frame_duration", "20",  # 20ms 帧大小，低延迟
                "-application", "voip",  # 优化语音
                "-f", "ogg",
                "-"
            ]
            process = subprocess.Popen(
                ffmpeg_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0  # 无缓冲
            )

            # MediaPlayer 读取 Opus 流
            audio = MediaPlayer(
                file=process.stdout,
                format="ogg",
                options={"ac": "1", "ar": "48000"}
            )
            relay = MediaRelay()
        return relay.subscribe(audio.audio), relay.subscribe(webcam.video)

def force_codec(pc, sender, forced_codec):
    kind = forced_codec.split("/")[0]
    codecs = RTCRtpSender.getCapabilities(kind).codecs
    transceiver = next(t for t in pc.getTransceivers() if t.sender == sender)
    transceiver.setCodecPreferences(
        [codec for codec in codecs if codec.mimeType == forced_codec]
    )


async def index(request):
    content = open(os.path.join(ROOT, "index.html"), "r").read()
    return web.Response(content_type="text/html", text=content)


async def javascript(request):
    content = open(os.path.join(ROOT, "client.js"), "r").read()
    return web.Response(content_type="application/javascript", text=content)


async def offer(request):
    params = await request.json()
    offer = RTCSessionDescription(sdp=params["sdp"], type=params["type"])

    pc = RTCPeerConnection()
    pcs.add(pc)

    @pc.on("connectionstatechange")
    async def on_connectionstatechange():
        print("Connection state is %s" % pc.connectionState)
        if pc.connectionState == "failed":
            await pc.close()
            pcs.discard(pc)

    # open media source
    audio, video = create_local_tracks(
        args.play_from, decode=not args.play_without_decoding
    )

    if audio:
        audio_sender = pc.addTrack(audio)
        if args.audio_codec:
            force_codec(pc, audio_sender, args.audio_codec)
        elif args.play_without_decoding:
            raise Exception("You must specify the audio codec using --audio-codec")

    if video:
        video_sender = pc.addTrack(video)
        if args.video_codec:
            force_codec(pc, video_sender, args.video_codec)
        elif args.play_without_decoding:
            raise Exception("You must specify the video codec using --video-codec")

    await pc.setRemoteDescription(offer)

    answer = await pc.createAnswer()
    await pc.setLocalDescription(answer)

    return web.Response(
        content_type="application/json",
        text=json.dumps(
            {"sdp": pc.localDescription.sdp, "type": pc.localDescription.type}
        ),
    )


pcs = set()


async def on_shutdown(app):
    # close peer connections
    coros = [pc.close() for pc in pcs]
    await asyncio.gather(*coros)
    pcs.clear()
    # release resources
    if webcam:
        webcam.release()
    if audio_stream:
        audio_stream.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="WebRTC webcam demo")
    parser.add_argument("--cert-file", help="SSL certificate file (for HTTPS)", default="cert.pem")
    parser.add_argument("--key-file", help="SSL key file (for HTTPS)", default="key.pem")
    parser.add_argument("--play-from", help="Read the media from a file and sent it.")
    parser.add_argument(
        "--play-without-decoding",
        help=(
            "Read the media without decoding it (experimental). "
            "For now it only works with an MPEGTS container with only H.264 video."
        ),
        action="store_true",
    )
    parser.add_argument(
        "--host", default="0.0.0.0", help="Host for HTTP server (default: 0.0.0.0)"
    )
    parser.add_argument(
        "--port", type=int, default=8443, help="Port for HTTP server (default: 8443 for HTTPS)"
    )
    parser.add_argument("--verbose", "-v", action="count")
    parser.add_argument(
        "--audio-codec", help="Force a specific audio codec (e.g. audio/opus)"
    )
    parser.add_argument(
        "--video-codec", help="Force a specific video codec (e.g. video/H264)"
    )

    args = parser.parse_args()

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG)
    else:
        logging.basicConfig(level=logging.INFO)

    try:
        ssl_context = ssl.SSLContext()
        ssl_context.load_cert_chain(args.cert_file, args.key_file)
        print(f"使用 HTTPS，证书文件: {args.cert_file}, 密钥文件: {args.key_file}")
    except FileNotFoundError:
        print("警告：未找到 SSL 证书或密钥文件，将生成自签名证书。")
        import subprocess
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", "key.pem", "-out", "cert.pem", "-days", "365", "-nodes", "-subj", "/CN=localhost"])
        ssl_context = ssl.SSLContext()
        ssl_context.load_cert_chain("cert.pem", "key.pem")
    except Exception as e:
        print(f"设置 HTTPS 失败: {e}")
        ssl_context = None

    app = web.Application()
    app.on_shutdown.append(on_shutdown)
    app.router.add_get("/", index)
    app.router.add_get("/client.js", javascript)
    app.router.add_post("/offer", offer)
    web.run_app(app, host=args.host, port=args.port, ssl_context=ssl_context)
