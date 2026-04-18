"""
ADB模块异常定义
"""


class ADBError(Exception):
    """ADB操作基础异常"""
    def __init__(self, message, command=None, device=None):
        super().__init__(message)
        self.command = command
        self.device = device
        self.message = message
    
    def __str__(self):
        parts = [self.message]
        if self.device:
            parts.append(f"Device: {self.device}")
        if self.command:
            parts.append(f"Command: {self.command}")
        return " | ".join(parts)


class DeviceNotFoundError(ADBError):
    """设备未找到异常"""
    def __init__(self, device_id):
        super().__init__(f"Device not found: {device_id}", device=device_id)
        self.device_id = device_id


class CommandTimeoutError(ADBError):
    """命令超时异常"""
    def __init__(self, command, timeout, device=None):
        super().__init__(f"Command timed out after {timeout}s: {command}", command=command, device=device)
        self.timeout = timeout


class DeviceOfflineError(ADBError):
    """设备离线异常"""
    def __init__(self, device_id):
        super().__init__(f"Device offline: {device_id}", device=device_id)
        self.device_id = device_id


class ScreenshotError(ADBError):
    """截图失败异常"""
    pass


class AppNotFoundError(ADBError):
    """应用未找到异常"""
    def __init__(self, package_name, device=None):
        super().__init__(f"App not found: {package_name}", device=device)
        self.package_name = package_name


class EmulatorControlError(ADBError):
    """模拟器控制异常"""
    pass