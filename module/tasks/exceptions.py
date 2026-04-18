"""
任务系统异常定义
"""

from typing import Optional


class TaskError(Exception):
    """任务系统基础异常"""
    
    def __init__(self, message: str, task_id: Optional[str] = None):
        self.message = message
        self.task_id = task_id
        super().__init__(self.message)
    
    def __str__(self):
        if self.task_id:
            return f"[任务 {self.task_id}] {self.message}"
        return self.message


class TaskExecutionError(TaskError):
    """任务执行异常"""
    
    def __init__(self, message: str, task_id: Optional[str] = None, state: Optional[str] = None):
        self.state = state
        super().__init__(message, task_id)
    
    def __str__(self):
        base_msg = super().__str__()
        if self.state:
            return f"{base_msg} (状态: {self.state})"
        return base_msg


class TaskTimeoutError(TaskError):
    """任务超时异常"""
    
    def __init__(self, message: str, task_id: Optional[str] = None, timeout_seconds: Optional[int] = None):
        self.timeout_seconds = timeout_seconds
        super().__init__(message, task_id)
    
    def __str__(self):
        base_msg = super().__str__()
        if self.timeout_seconds:
            return f"{base_msg} (超时时间: {self.timeout_seconds}秒)"
        return base_msg


class TaskConfigError(TaskError):
    """任务配置异常"""
    pass


class TaskDeviceError(TaskError):
    """任务设备异常"""
    
    def __init__(self, message: str, task_id: Optional[str] = None, device_id: Optional[str] = None):
        self.device_id = device_id
        super().__init__(message, task_id)
    
    def __str__(self):
        base_msg = super().__str__()
        if self.device_id:
            return f"{base_msg} (设备: {self.device_id})"
        return base_msg


class TaskImageRecognitionError(TaskError):
    """图像识别异常"""
    
    def __init__(self, message: str, task_id: Optional[str] = None, image_path: Optional[str] = None):
        self.image_path = image_path
        super().__init__(message, task_id)


class TaskOCRError(TaskError):
    """OCR识别异常"""
    pass