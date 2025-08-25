import pygetwindow as gw
import psutil
import win32gui # type: ignore
import win32process # type: ignore
import win32con
import win32api
import ctypes
def get_window_info(target_title_substring):
    # 获取所有窗口
    windows = gw.getAllTitles()
    
    # 查找包含目标标题子字符串的窗口
    for window_title in windows:
        if target_title_substring.lower() in window_title.lower() and window_title:  # 忽略空标题
            # 获取窗口句柄
            hwnd = win32gui.FindWindow(None, window_title)
            if hwnd:
                # 获取进程 ID
                thread_id, pid = win32process.GetWindowThreadProcessId(hwnd)
                # 获取进程信息
                process = psutil.Process(pid
                                         )
                exe_name = process.name()  # 可执行文件名，如 'Code.exe'
                # 获取窗口类名
                class_name = win32gui.GetClassName(hwnd)
                # 构造 OBS 格式
                obs_window_format = f"{window_title}:{class_name}:{exe_name}"
                return obs_window_format
    return None

# 示例：查找 Visual Studio Code 窗口
# target = "人脸识别"  # 你可以替换为其他窗口的部分标题
# window_format = get_window_info(target)
# if window_format:
#     print(f"找到的窗口格式: {window_format}")
# else:
#     print(f"未找到包含 '{target}' 的窗口")

def get_window_info1(target_title_substring):
    # 获取所有窗口
    windows = gw.getAllTitles()
    
    # 查找包含目标标题子字符串的窗口
    for window_title in windows:
        if target_title_substring.lower() in window_title.lower() and window_title:  # 忽略空标题
            # 获取窗口句柄
            hwnd = win32gui.FindWindow(None, window_title)
            if hwnd:
                # 获取进程 ID
                thread_id, pid = win32process.GetWindowThreadProcessId(hwnd)
                # 获取进程信息
                process = psutil.Process(pid
                                         )
                exe_name = process.name()  # 可执行文件名，如 'Code.exe'
                # 获取窗口类名
                class_name = win32gui.GetClassName(hwnd)
                # 构造 OBS 格式
                obs_window_format = f"{window_title}"

                # 将窗口置顶（可选）
                win32gui.SetForegroundWindow(hwnd)
                
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)  # 恢复窗口（如果最小化）

                # 获取窗口的客户区矩形
                rect = win32gui.GetClientRect(hwnd)
                
                print("rect is:", rect)
                
                # 将客户区坐标转换为屏幕坐标
                left, top = win32gui.ClientToScreen(hwnd, (0, 0))
                right, bottom = win32gui.ClientToScreen(hwnd, (rect[2], rect[3]))
                
                # 获取窗口的完整矩形（包括边框和标题栏）
                window_rect = win32gui.GetWindowRect(hwnd)
                print("window_rect is:", window_rect)
                border_thickness = left - window_rect[0]  # 计算边框厚度
                title_bar_height = top - window_rect[1]   # 计算标题栏高度

                # 调整区域以包含边框和标题栏
                adjusted_left = left - border_thickness
                adjusted_top = top - title_bar_height
                adjusted_right = right + border_thickness
                adjusted_bottom = bottom + border_thickness

                print(adjusted_left, adjusted_top, adjusted_right, adjusted_bottom)

                return (adjusted_left, adjusted_top, adjusted_right, adjusted_bottom)
    return None

def get_dpi_win32():
    try:
        hdc = win32gui.GetDC(0)
        dpi = win32api.GetDeviceCaps(hdc, 88)  # 88 = LOGPIXELSX
        win32api.ReleaseDC(0, hdc)
        scaling_factor = dpi / 96.0
        return scaling_factor
    except Exception as e:
        print(f"Error getting DPI: {e}")
        return 1.0

def get_window_info3(target_title_substring):
    # 获取所有窗口
    windows = gw.getAllTitles()
    
    # 查找包含目标标题子字符串的窗口
    for window_title in windows:
        if target_title_substring.lower() in window_title.lower() and window_title:  # 忽略空标题
            # 获取窗口句柄
            hwnd = win32gui.FindWindow(None, window_title)
            if hwnd:
                # 获取进程 ID
                thread_id, pid = win32process.GetWindowThreadProcessId(hwnd)
                # 获取进程信息
                process = psutil.Process(pid
                                         )
                exe_name = process.name()  # 可执行文件名，如 'Code.exe'
                # 获取窗口类名
                class_name = win32gui.GetClassName(hwnd)
                # 构造 OBS 格式
                obs_window_format = f"{window_title}"

                # 将窗口置顶并确保可见
                win32gui.SetForegroundWindow(hwnd)
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)

                # 获取窗口的客户区矩形
                rect = win32gui.GetClientRect(hwnd)
                # 将客户区坐标转换为屏幕坐标（逻辑坐标）
                left, top = win32gui.ClientToScreen(hwnd, (0, 0))
                right, bottom = win32gui.ClientToScreen(hwnd, (rect[2], rect[3]))
                
                # 获取窗口的完整矩形（包括边框和标题栏）
                window_rect = win32gui.GetWindowRect(hwnd)
                border_thickness = left - window_rect[0]  # 计算边框厚度
                title_bar_height = top - window_rect[1]   # 计算标题栏高度

                # 调整区域以包含边框和标题栏（逻辑坐标）
                adjusted_left = left - border_thickness
                adjusted_top = top - title_bar_height
                adjusted_right = right + border_thickness
                adjusted_bottom = bottom + border_thickness

                # 获取DPI缩放比例并转换为物理坐标
                dpi_scale = get_dpi_win32()
                physical_left = int(adjusted_left * dpi_scale)
                physical_top = int(adjusted_top * dpi_scale)
                physical_right = int(adjusted_right * dpi_scale)
                physical_bottom = int(adjusted_bottom * dpi_scale)

                print(f"DPI缩放比例: {dpi_scale}")
                print(f"逻辑坐标: ({adjusted_left}, {adjusted_top}, {adjusted_right}, {adjusted_bottom})")
                print(f"物理坐标: ({physical_left}, {physical_top}, {physical_right}, {physical_bottom})")
                
                return (physical_left, physical_top, physical_right, physical_bottom)
    return None




def get_dpi_scale():
    """使用ctypes获取系统DPI缩放比例"""
    # 设置进程为DPI感知，避免系统自动缩放
    ctypes.windll.user32.SetProcessDPIAware()
    
    # 获取主显示器的DPI
    dc = ctypes.windll.user32.GetDC(0)
    dpi_x = ctypes.windll.gdi32.GetDeviceCaps(dc, win32con.LOGPIXELSX)
    ctypes.windll.user32.ReleaseDC(0, dc)
    
    return dpi_x / 96.0  # 默认DPI为96



def get_window_info2(target_title_substring):
    # 获取所有窗口
    windows = gw.getAllTitles()
    
    # 查找包含目标标题子字符串的窗口
    for window_title in windows:
        if target_title_substring.lower() in window_title.lower() and window_title:  # 忽略空标题
            # 获取窗口句柄
            hwnd = win32gui.FindWindow(None, window_title)
            if hwnd:
                # 获取进程 ID
                thread_id, pid = win32process.GetWindowThreadProcessId(hwnd)
                # 获取进程信息
                process = psutil.Process(pid
                                         )
                exe_name = process.name()  # 可执行文件名，如 'Code.exe'
                # 获取窗口类名
                class_name = win32gui.GetClassName(hwnd)
                # 将窗口置顶并确保可见
                win32gui.SetForegroundWindow(hwnd)
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)

                # 获取窗口的客户区矩形
                rect = win32gui.GetClientRect(hwnd)
                # 将客户区坐标转换为屏幕坐标（逻辑坐标）
                left, top = win32gui.ClientToScreen(hwnd, (0, 0))
                right, bottom = win32gui.ClientToScreen(hwnd, (rect[2], rect[3]))
                
                # 获取窗口的完整矩形（包括边框和标题栏）
                window_rect = win32gui.GetWindowRect(hwnd)
                border_thickness = left - window_rect[0]  # 计算边框厚度
                title_bar_height = top - window_rect[1]   # 计算标题栏高度

                # 调整区域以包含边框和标题栏（逻辑坐标）
                adjusted_left = left - border_thickness
                adjusted_top = top - title_bar_height
                adjusted_right = right + border_thickness
                adjusted_bottom = bottom + border_thickness

                # 获取DPI缩放比例并转换为物理坐标
                dpi_scale = get_dpi_scale()
                physical_left = int(adjusted_left * dpi_scale)
                physical_top = int(adjusted_top * dpi_scale)
                physical_right = int(adjusted_right * dpi_scale)
                physical_bottom = int(adjusted_bottom * dpi_scale)

                print(f"DPI缩放比例: {dpi_scale}")
                print(f"逻辑坐标: ({adjusted_left}, {adjusted_top}, {adjusted_right}, {adjusted_bottom})")
                print(f"物理坐标: ({physical_left}, {physical_top}, {physical_right}, {physical_bottom})")
                
                return (physical_left, physical_top, physical_right, physical_bottom)
    return None
