"""
工具模块异常类
"""


class UtilsError(Exception):
    """工具模块基础异常类"""
    
    def __init__(self, message: str, details: str = None):
        self.message = message
        self.details = details
        super().__init__(self.message)
    
    def __str__(self):
        if self.details:
            return f"{self.message} | Details: {self.details}"
        return self.message


class ConfigLoadError(UtilsError):
    """配置加载异常"""
    pass


class FileTransferError(UtilsError):
    """文件传输异常"""
    
    def __init__(self, message: str, source_path: str = None, target_path: str = None, details: str = None):
        self.source_path = source_path
        self.target_path = target_path
        super().__init__(message, details)
    
    def __str__(self):
        base_msg = super().__str__()
        if self.source_path and self.target_path:
            return f"{base_msg} | Source: {self.source_path} -> Target: {self.target_path}"
        return base_msg


class UserDataError(UtilsError):
    """用户数据操作异常"""
    
    def __init__(self, message: str, user_id: str = None, operation: str = None, details: str = None):
        self.user_id = user_id
        self.operation = operation
        super().__init__(message, details)
    
    def __str__(self):
        base_msg = super().__str__()
        if self.user_id and self.operation:
            return f"{base_msg} | User: {self.user_id}, Operation: {self.operation}"
        return base_msg


class ADBConnectionError(UtilsError):
    """ADB连接异常"""
    
    def __init__(self, message: str, device_id: str = None, details: str = None):
        self.device_id = device_id
        super().__init__(message, details)
    
    def __str__(self):
        base_msg = super().__str__()
        if self.device_id:
            return f"{base_msg} | Device: {self.device_id}"
        return base_msg


class RootOperationError(UtilsError):
    """Root操作异常"""
    
    def __init__(self, message: str, device_id: str = None, command: str = None, details: str = None):
        self.device_id = device_id
        self.command = command
        super().__init__(message, details)
    
    def __str__(self):
        base_msg = super().__str__()
        parts = []
        if self.device_id:
            parts.append(f"Device: {self.device_id}")
        if self.command:
            parts.append(f"Command: {self.command}")
        if parts:
            return f"{base_msg} | {', '.join(parts)}"
        return base_msg