"""
统一的失败截图保存工具模块

该模块整合了原来分散在多个文件中的截图保存功能：
- jiyang.py 的 save_failure_screenshot_before_close()
- multi_emulator_pyqt.py 的 _save_failure_screenshot()

功能：
- 统一的截图保存接口
- 防重复保存机制（5秒内相同错误不重复保存）
- 自动清理过期缓存
- 支持自定义图片或自动截图
"""

import os
import time
import cv2
from datetime import datetime
from typing import Optional, Union
from threading import Lock

from module.base.logger_manager import logger
from module.base.error_codes import get_error_code_manager


class FailureScreenshotManager:
    """
    失败截图管理器

    负责：
    - 保存失败时的游戏截图
    - 防止短时间内重复保存相同错误
    - 管理截图文件命名
    """

    # 失败截图保存目录
    FAIL_DIR = r"C:\data\fail"

    # 防重复保存缓存
    _recent_saves = {}
    _lock = Lock()

    # 防重复保存的时间窗口（秒）
    DEDUP_WINDOW = 5

    # 缓存过期时间（秒）
    CACHE_EXPIRE = 300  # 5分钟

    @classmethod
    def save_failure_screenshot(
        cls,
        task_id: Union[int, str],
        error_code: Union[int, str],
        task_name: str = "",
        extra_msg: str = "",
        device_id: str = None,
        image=None
    ) -> Optional[str]:
        """
        保存失败截图

        Args:
            task_id: 任务ID（detail_id）
            error_code: 错误码（int）或特殊字符串（"timeout", "exception"）
            task_name: 任务/用户名称（用于文件名）
            extra_msg: 额外信息（附加到错误描述后）
            device_id: 设备ID（用于获取正确设备的截图）
            image: 预先截取的图片。如果为None，将自动截图

        Returns:
            保存成功返回文件路径，否则返回None
        """
        try:
            # 云端模式判断：只有数字ID才保存（云端任务ID是数字）
            if not str(task_id).isdigit():
                logger.debug(f"非云端模式任务，跳过保存失败截图: {task_id}")
                return None

            # 防重复保存检查
            cache_key = f"{task_id}_{error_code}"
            current_time = time.time()

            with cls._lock:
                # 清理过期缓存
                expired_keys = [
                    k for k, v in cls._recent_saves.items()
                    if current_time - v > cls.CACHE_EXPIRE
                ]
                for k in expired_keys:
                    del cls._recent_saves[k]

                # 检查是否在去重窗口内
                if cache_key in cls._recent_saves:
                    if current_time - cls._recent_saves[cache_key] < cls.DEDUP_WINDOW:
                        logger.debug(f"跳过重复保存截图: {cache_key}")
                        return None

                cls._recent_saves[cache_key] = current_time

            # 确保目录存在
            if not os.path.exists(cls.FAIL_DIR):
                os.makedirs(cls.FAIL_DIR)

            # 获取截图
            if image is None:
                from module.base.method.adb import screenshot
                image = screenshot(device_id=device_id)

            if image is None:
                logger.warning("无法获取截图，跳过保存失败截图")
                return None

            # 构建文件名
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            error_desc = cls._get_error_description(error_code, extra_msg)

            # 清理文件名中的非法字符
            if task_name:
                task_name = cls._sanitize_filename(str(task_name))

            if task_name:
                filename = f"{task_id}_{task_name}_{error_desc}_{timestamp}.png"
            else:
                filename = f"{task_id}_{error_desc}_{timestamp}.png"

            filepath = os.path.join(cls.FAIL_DIR, filename)

            # 使用 cv2.imencode 保存（避免中文路径问题）
            _, img_encoded = cv2.imencode('.png', image)
            with open(filepath, 'wb') as f:
                f.write(img_encoded.tobytes())

            logger.info(f"📸 已保存失败截图: {filename}")
            return filepath

        except Exception as e:
            logger.error(f"保存失败截图时出错: {e}")
            return None

    @classmethod
    def _get_error_description(cls, error_code: Union[int, str], extra_msg: str = "") -> str:
        """
        获取错误描述字符串（用于文件名）

        Args:
            error_code: 错误码或字符串
            extra_msg: 额外信息

        Returns:
            处理后的错误描述字符串
        """
        if isinstance(error_code, str):
            # 处理特殊字符串错误码
            if error_code == "exception":
                desc = f"exception_{extra_msg[:30]}" if extra_msg else "exception"
            elif error_code == "timeout":
                desc = "timeout"
            else:
                desc = error_code
        else:
            # 使用 ErrorCodeManager 获取英文描述
            manager = get_error_code_manager()
            desc = manager.get_error_message(error_code, lang='en')

        # 清理非法字符
        return cls._sanitize_filename(desc)

    @classmethod
    def _sanitize_filename(cls, name: str) -> str:
        """清理文件名中的非法字符"""
        illegal_chars = [':', '/', '\\', '*', '?', '"', '<', '>', '|']
        for char in illegal_chars:
            name = name.replace(char, '_')
        return name


# 向后兼容的便捷函数
def save_failure_screenshot(
    task_id,
    error_code,
    task_name="",
    extra_msg="",
    device_id=None,
    image=None
) -> Optional[str]:
    """
    保存失败截图的便捷函数

    这是 FailureScreenshotManager.save_failure_screenshot() 的包装函数，
    提供向后兼容的接口。
    """
    return FailureScreenshotManager.save_failure_screenshot(
        task_id=task_id,
        error_code=error_code,
        task_name=task_name,
        extra_msg=extra_msg,
        device_id=device_id,
        image=image
    )


# 向后兼容别名（兼容旧代码中的函数名）
save_failure_screenshot_before_close = save_failure_screenshot
