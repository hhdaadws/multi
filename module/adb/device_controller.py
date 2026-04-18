"""
设备控制器 - 实现点击、滑动、按键等基础操作
"""

import time
import cv2
import numpy as np
from typing import Tuple, Optional, List, Union

from .adb_manager import ADBManager
from .exceptions import ADBError, DeviceNotFoundError


class DeviceController:
    """
    设备控制器 - 负责设备的基础交互操作
    
    功能包括:
    - 点击操作
    - 滑动操作  
    - 按键操作
    - 文本输入
    - 屏幕相关操作
    """
    
    def __init__(self, adb_manager: ADBManager, device_id: str):
        """
        初始化设备控制器
        
        Args:
            adb_manager: ADB管理器实例
            device_id: 目标设备ID
        """
        self.adb_manager = adb_manager
        self.device_id = device_id
        self._verify_device()
    
    def _verify_device(self):
        """验证设备是否可用"""
        if not self.adb_manager.is_device_online(self.device_id):
            raise DeviceNotFoundError(self.device_id)
    
    def _log(self, message: str, level: str = "INFO"):
        """记录日志"""
        self.adb_manager._log(message, level, self.device_id)
    
    def _execute(self, command: List[str], timeout: Optional[int] = None) -> Tuple[int, str, str]:
        """执行ADB命令"""
        return self.adb_manager.execute_command(self.device_id, command, timeout)
    
    # ==================== 点击操作 ====================
    
    def tap(self, x: int, y: int, duration: Optional[int] = None) -> bool:
        """
        点击屏幕指定坐标
        
        Args:
            x: X坐标
            y: Y坐标
            duration: 点击持续时间(毫秒)，None为瞬时点击
            
        Returns:
            操作是否成功
        """
        try:
            if duration is not None:
                # 长按点击
                command = ["shell", "input", "touchscreen", "swipe", str(x), str(y), str(x), str(y), str(duration)]
            else:
                # 瞬时点击
                command = ["shell", "input", "tap", str(x), str(y)]
            
            returncode, stdout, stderr = self._execute(command, timeout=10)
            
            if returncode == 0:
                self._log(f"Tap successful at ({x}, {y})" + (f" for {duration}ms" if duration else ""))
                return True
            else:
                self._log(f"Tap failed at ({x}, {y}): {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Tap error at ({x}, {y}): {e}", "ERROR")
            return False
    
    def double_tap(self, x: int, y: int, interval: int = 100) -> bool:
        """
        双击指定坐标
        
        Args:
            x: X坐标
            y: Y坐标
            interval: 两次点击间隔(毫秒)
            
        Returns:
            操作是否成功
        """
        success1 = self.tap(x, y)
        if success1:
            time.sleep(interval / 1000.0)
            success2 = self.tap(x, y)
            return success1 and success2
        return False
    
    def long_press(self, x: int, y: int, duration: int = 1000) -> bool:
        """
        长按指定坐标
        
        Args:
            x: X坐标
            y: Y坐标  
            duration: 长按持续时间(毫秒)
            
        Returns:
            操作是否成功
        """
        return self.tap(x, y, duration)
    
    # ==================== 滑动操作 ====================
    
    def swipe(self, start_x: int, start_y: int, end_x: int, end_y: int, 
              duration: int = 500) -> bool:
        """
        滑动操作
        
        Args:
            start_x: 起始X坐标
            start_y: 起始Y坐标
            end_x: 结束X坐标
            end_y: 结束Y坐标
            duration: 滑动持续时间(毫秒)
            
        Returns:
            操作是否成功
        """
        try:
            command = ["shell", "input", "swipe", str(start_x), str(start_y), 
                      str(end_x), str(end_y), str(duration)]
            
            returncode, stdout, stderr = self._execute(command, timeout=15)
            
            if returncode == 0:
                self._log(f"Swipe successful from ({start_x}, {start_y}) to ({end_x}, {end_y})")
                return True
            else:
                self._log(f"Swipe failed: {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Swipe error: {e}", "ERROR")
            return False
    
    def swipe_up(self, start_x: int = 300, distance: int = 200, duration: int = 500) -> bool:
        """
        向上滑动
        
        Args:
            start_x: 起始X坐标
            distance: 滑动距离
            duration: 持续时间
        """
        # 假设屏幕高度为800，可以动态获取
        start_y = 600
        end_y = start_y - distance
        return self.swipe(start_x, start_y, start_x, end_y, duration)
    
    def swipe_down(self, start_x: int = 300, distance: int = 200, duration: int = 500) -> bool:
        """
        向下滑动
        
        Args:
            start_x: 起始X坐标  
            distance: 滑动距离
            duration: 持续时间
        """
        start_y = 200
        end_y = start_y + distance
        return self.swipe(start_x, start_y, start_x, end_y, duration)
    
    def swipe_left(self, start_y: int = 400, distance: int = 200, duration: int = 500) -> bool:
        """向左滑动"""
        start_x = 600
        end_x = start_x - distance
        return self.swipe(start_x, start_y, end_x, start_y, duration)
    
    def swipe_right(self, start_y: int = 400, distance: int = 200, duration: int = 500) -> bool:
        """向右滑动"""
        start_x = 200
        end_x = start_x + distance
        return self.swipe(start_x, start_y, end_x, start_y, duration)
    
    # ==================== 按键操作 ====================
    
    def press_key(self, keycode: Union[int, str]) -> bool:
        """
        按键操作
        
        Args:
            keycode: 按键码(数字)或按键名称(字符串)
            
        Returns:
            操作是否成功
        """
        try:
            command = ["shell", "input", "keyevent", str(keycode)]
            returncode, stdout, stderr = self._execute(command, timeout=10)
            
            if returncode == 0:
                self._log(f"Key press successful: {keycode}")
                return True
            else:
                self._log(f"Key press failed: {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Key press error: {e}", "ERROR")
            return False
    
    def press_back(self) -> bool:
        """按返回键"""
        return self.press_key("KEYCODE_BACK")
    
    def press_home(self) -> bool:
        """按Home键"""
        return self.press_key("KEYCODE_HOME")
    
    def press_menu(self) -> bool:
        """按菜单键"""
        return self.press_key("KEYCODE_MENU")
    
    def press_power(self) -> bool:
        """按电源键"""
        return self.press_key("KEYCODE_POWER")
    
    def press_volume_up(self) -> bool:
        """音量+"""
        return self.press_key("KEYCODE_VOLUME_UP")
    
    def press_volume_down(self) -> bool:
        """音量-"""
        return self.press_key("KEYCODE_VOLUME_DOWN")
    
    # ==================== 文本输入 ====================
    
    def input_text(self, text: str, clear_first: bool = False) -> bool:
        """
        输入文本
        
        Args:
            text: 要输入的文本
            clear_first: 是否先清空当前输入框
            
        Returns:
            操作是否成功
        """
        try:
            if clear_first:
                # 先清空输入框 (Ctrl+A -> Delete)
                self.press_key("KEYCODE_CTRL_LEFT")
                self.press_key("KEYCODE_A") 
                self.press_key("KEYCODE_DEL")
                time.sleep(0.1)
            
            # 转义特殊字符
            escaped_text = text.replace(" ", "%s").replace("&", "\\&")
            command = ["shell", "input", "text", escaped_text]
            
            returncode, stdout, stderr = self._execute(command, timeout=15)
            
            if returncode == 0:
                self._log(f"Text input successful: '{text}'")
                return True
            else:
                self._log(f"Text input failed: {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Text input error: {e}", "ERROR")
            return False
    
    # ==================== 屏幕操作 ====================
    
    def get_screen_size(self) -> Optional[Tuple[int, int]]:
        """
        获取屏幕分辨率
        
        Returns:
            (width, height) 或 None
        """
        try:
            command = ["shell", "wm", "size"]
            returncode, stdout, stderr = self._execute(command)
            
            if returncode == 0 and stdout:
                # 解析输出: "Physical size: 1080x1920"
                for line in stdout.split('\n'):
                    if 'size:' in line:
                        size_part = line.split('size:')[1].strip()
                        if 'x' in size_part:
                            width, height = map(int, size_part.split('x'))
                            self._log(f"Screen size: {width}x{height}")
                            return (width, height)
            
            self._log("Failed to get screen size", "WARNING")
            return None
            
        except Exception as e:
            self._log(f"Get screen size error: {e}", "ERROR")
            return None
    
    def get_screen_density(self) -> Optional[int]:
        """
        获取屏幕密度
        
        Returns:
            DPI值 或 None
        """
        try:
            command = ["shell", "wm", "density"]
            returncode, stdout, stderr = self._execute(command)
            
            if returncode == 0 and stdout:
                # 解析输出: "Physical density: 320"
                for line in stdout.split('\n'):
                    if 'density:' in line:
                        density_part = line.split('density:')[1].strip()
                        if density_part.isdigit():
                            density = int(density_part)
                            self._log(f"Screen density: {density}")
                            return density
            
            self._log("Failed to get screen density", "WARNING")
            return None
            
        except Exception as e:
            self._log(f"Get screen density error: {e}", "ERROR")
            return None
    
    def is_screen_on(self) -> bool:
        """检查屏幕是否点亮"""
        try:
            command = ["shell", "dumpsys", "display", "|", "grep", "-E", "Display Power|Screen"]
            returncode, stdout, stderr = self._execute(command)
            
            if returncode == 0:
                # 简单检查关键词
                return "ON" in stdout.upper() or "AWAKE" in stdout.upper()
            
            return False
            
        except Exception as e:
            self._log(f"Check screen state error: {e}", "ERROR")
            return False
    
    def wake_up(self) -> bool:
        """唤醒设备"""
        if not self.is_screen_on():
            return self.press_power()
        return True
    
    def screenshot_to_file(self, local_path: str, quality: int = 100) -> bool:
        """
        截图并保存到本地文件
        
        Args:
            local_path: 本地文件路径
            quality: 图片质量 (1-100)
            
        Returns:
            操作是否成功
        """
        try:
            # 在设备上截图
            device_path = "/sdcard/screenshot_temp.png"
            command = ["shell", "screencap", "-p", device_path]
            returncode, stdout, stderr = self._execute(command, timeout=10)
            
            if returncode != 0:
                self._log(f"Screenshot command failed: {stderr}", "ERROR")
                return False
            
            # 拉取文件到本地
            pull_command = ["pull", device_path, local_path]
            returncode, stdout, stderr = self._execute(pull_command, timeout=15)
            
            if returncode == 0:
                # 清理设备上的临时文件
                self._execute(["shell", "rm", device_path])
                self._log(f"Screenshot saved to: {local_path}")
                return True
            else:
                self._log(f"Screenshot pull failed: {stderr}", "ERROR")
                return False
                
        except Exception as e:
            self._log(f"Screenshot error: {e}", "ERROR")
            return False
    
    # ==================== 手势操作 ====================
    
    def pinch_zoom_in(self, center_x: int, center_y: int, scale: float = 2.0) -> bool:
        """
        放大手势
        
        Args:
            center_x: 中心X坐标
            center_y: 中心Y坐标
            scale: 缩放比例
        """
        # 简化的放大手势实现
        offset = int(100 * scale)
        
        # 模拟两个手指从中心向外移动
        success1 = self.swipe(center_x, center_y, center_x - offset, center_y - offset, 500)
        time.sleep(0.05)
        success2 = self.swipe(center_x, center_y, center_x + offset, center_y + offset, 500)
        
        return success1 and success2
    
    def pinch_zoom_out(self, center_x: int, center_y: int, scale: float = 0.5) -> bool:
        """
        缩小手势
        
        Args:
            center_x: 中心X坐标
            center_y: 中心Y坐标  
            scale: 缩放比例
        """
        offset = int(100 / scale)
        
        # 模拟两个手指从外向中心移动
        success1 = self.swipe(center_x - offset, center_y - offset, center_x, center_y, 500)
        time.sleep(0.05)
        success2 = self.swipe(center_x + offset, center_y + offset, center_x, center_y, 500)
        
        return success1 and success2
    
    # ==================== 便捷方法 ====================
    
    def wait_and_tap(self, x: int, y: int, wait_seconds: float = 1.0) -> bool:
        """等待后点击"""
        time.sleep(wait_seconds)
        return self.tap(x, y)
    
    def tap_if_exists(self, x: int, y: int, check_screenshot=None) -> bool:
        """如果目标存在则点击（需要配合OCR或图像识别）"""
        # 这里可以扩展图像识别逻辑
        return self.tap(x, y)
    
    def multi_tap(self, coordinates: List[Tuple[int, int]], interval: float = 0.1) -> bool:
        """多点连续点击"""
        success = True
        for i, (x, y) in enumerate(coordinates):
            if i > 0:
                time.sleep(interval)
            success &= self.tap(x, y)
        return success