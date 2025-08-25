import cv2

cap = cv2.VideoCapture("/dev/video2")  # 摄像头或视频文件
if not cap.isOpened:
    print("cap is not open!")
else:
    print("cap is open!!!!!!!!!!!!!!!!!")
frame_count = 0

while True:
    ret, frame_bgr = cap.read()
    if not ret:
        print("ret is error!")
        break

    # 检查帧是否有效
    if frame_bgr is None:
        print("警告：读取到空帧！")
        continue

    # 显示帧（可调整频率）
    if frame_count % 1 == 0:
        cv2.imshow("Recording with PIP1", frame_bgr)
        key = cv2.waitKey(1)
        if key == ord('q'):
            break

    frame_count += 1

cap.release()
cv2.destroyAllWindows() 





