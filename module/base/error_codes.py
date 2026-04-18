"""
统一的错误码定义和管理模块

该模块集中管理所有任务执行结果的错误码，包括：
- 错误码枚举定义
- 每个错误码对应的延迟时间配置
- 错误描述信息
- 配置文件覆盖支持
"""

from enum import IntEnum
from dataclasses import dataclass
from typing import Optional
from datetime import timedelta


class ErrorCode(IntEnum):
    """统一的任务执行结果错误码枚举"""

    # 成功状态
    SUCCESS = 0                    # 任务成功完成
    ALREADY_FOSTERED = 20          # 已在寄养中（需要OCR读取剩余时间）

    # 可恢复的失败状态
    NO_TARGET = 1                  # 找不到寄养目标
    KICKED = 2                     # 被顶号（账号冲突）
    GUILD_LEFT = 4                 # 检测到退寮

    # 配置错误
    INVALID_ACCOUNT = 2000         # 账号登录失效
    STUCK = 3000                   # 无法进入游戏界面（卡住）
    FANGKA_ERROR = 3999            # 放卡任务错误
    WRONG_SERVER = 5000            # 进错区/需要创建角色
    TREASURE_PAVILION = 6000       # 上架藏宝阁
    TIMEOUT = 7000                 # 任务执行超时

    # 特殊状态
    TIME_NOT_REACHED = 999         # 任务时间未到
    LOOP_ABNORMAL_END = 1000       # 主循环异常结束
    RETRY_NEEDED = 100             # 需要重试

    # 放卡相关错误码 (4000-4999)
    FANGKA_NO_CARD = 4001          # 无可用卡片
    FANGKA_OVER_HIGH = 4002        # 卡片超限(高星)
    FANGKA_OVER_LOW = 4003         # 卡片超限(低星)
    FANGKA_UNLOAD_FAIL = 4004      # 卸下按钮失败
    FANGKA_OCR_FAIL = 4005         # OCR解析失败
    FANGKA_SCREENSHOT_FAIL = 4006  # 截图失败
    FANGKA_CHECK_ERROR = 4007      # 检查异常
    FANGKA_USER_CANCEL = 4008      # 用户取消


@dataclass
class ErrorConfig:
    """错误码配置"""
    code: int
    delay_minutes: int             # 延迟分钟数
    description_cn: str            # 中文描述
    description_en: str            # 英文描述（用于文件名）
    is_success: bool = False       # 是否为成功状态
    is_invalid: bool = False       # 是否标记账号失效


# 默认错误码配置
DEFAULT_ERROR_CONFIGS = {
    ErrorCode.SUCCESS: ErrorConfig(
        code=ErrorCode.SUCCESS,
        delay_minutes=360,         # 6小时
        description_cn="寄养成功",
        description_en="success",
        is_success=True
    ),
    ErrorCode.ALREADY_FOSTERED: ErrorConfig(
        code=ErrorCode.ALREADY_FOSTERED,
        delay_minutes=30,          # 将被OCR结果覆盖
        description_cn="已寄养",
        description_en="fostered",
        is_success=True
    ),
    ErrorCode.NO_TARGET: ErrorConfig(
        code=ErrorCode.NO_TARGET,
        delay_minutes=60,          # 1小时
        description_cn="找不到寄养目标",
        description_en="no_target"
    ),
    ErrorCode.KICKED: ErrorConfig(
        code=ErrorCode.KICKED,
        delay_minutes=60,          # 1小时
        description_cn="被顶号",
        description_en="kicked"
    ),
    ErrorCode.GUILD_LEFT: ErrorConfig(
        code=ErrorCode.GUILD_LEFT,
        delay_minutes=360,         # 云端模式6小时
        description_cn="退寮",
        description_en="guild_left"
    ),
    ErrorCode.INVALID_ACCOUNT: ErrorConfig(
        code=ErrorCode.INVALID_ACCOUNT,
        delay_minutes=1,           # 最小延迟，需要人工处理
        description_cn="账号登录失效",
        description_en="invalid_account",
        is_invalid=True
    ),
    ErrorCode.STUCK: ErrorConfig(
        code=ErrorCode.STUCK,
        delay_minutes=60,          # 1小时
        description_cn="无法进入游戏界面",
        description_en="stuck"
    ),
    ErrorCode.FANGKA_ERROR: ErrorConfig(
        code=ErrorCode.FANGKA_ERROR,
        delay_minutes=30,          # 30分钟
        description_cn="放卡任务错误",
        description_en="fangka_error"
    ),
    ErrorCode.WRONG_SERVER: ErrorConfig(
        code=ErrorCode.WRONG_SERVER,
        delay_minutes=360,         # 6小时
        description_cn="区选错，请联系管理员",
        description_en="wrong_server"
    ),
    ErrorCode.TREASURE_PAVILION: ErrorConfig(
        code=ErrorCode.TREASURE_PAVILION,
        delay_minutes=1440,        # 24小时
        description_cn="上架藏宝阁",
        description_en="treasure_pavilion"
    ),
    ErrorCode.TIMEOUT: ErrorConfig(
        code=ErrorCode.TIMEOUT,
        delay_minutes=60,          # 1小时（可被配置覆盖）
        description_cn="任务执行超时",
        description_en="timeout"
    ),
    # 放卡相关错误码配置
    ErrorCode.FANGKA_NO_CARD: ErrorConfig(
        code=ErrorCode.FANGKA_NO_CARD,
        delay_minutes=14400,       # 240小时
        description_cn="无可用卡片",
        description_en="fangka_no_card"
    ),
    ErrorCode.FANGKA_OVER_HIGH: ErrorConfig(
        code=ErrorCode.FANGKA_OVER_HIGH,
        delay_minutes=13800,       # 230小时
        description_cn="卡片超限(高星)",
        description_en="fangka_over_high"
    ),
    ErrorCode.FANGKA_OVER_LOW: ErrorConfig(
        code=ErrorCode.FANGKA_OVER_LOW,
        delay_minutes=14400,       # 240小时
        description_cn="卡片超限(低星)",
        description_en="fangka_over_low"
    ),
    ErrorCode.FANGKA_UNLOAD_FAIL: ErrorConfig(
        code=ErrorCode.FANGKA_UNLOAD_FAIL,
        delay_minutes=600,         # 10小时
        description_cn="卸下按钮失败",
        description_en="fangka_unload_fail"
    ),
    ErrorCode.FANGKA_OCR_FAIL: ErrorConfig(
        code=ErrorCode.FANGKA_OCR_FAIL,
        delay_minutes=600,         # 10小时
        description_cn="OCR解析失败",
        description_en="fangka_ocr_fail"
    ),
    ErrorCode.FANGKA_SCREENSHOT_FAIL: ErrorConfig(
        code=ErrorCode.FANGKA_SCREENSHOT_FAIL,
        delay_minutes=600,         # 10小时
        description_cn="截图失败",
        description_en="fangka_screenshot_fail"
    ),
    ErrorCode.FANGKA_CHECK_ERROR: ErrorConfig(
        code=ErrorCode.FANGKA_CHECK_ERROR,
        delay_minutes=600,         # 10小时
        description_cn="检查异常",
        description_en="fangka_check_error"
    ),
    ErrorCode.FANGKA_USER_CANCEL: ErrorConfig(
        code=ErrorCode.FANGKA_USER_CANCEL,
        delay_minutes=600,         # 10小时
        description_cn="用户取消",
        description_en="fangka_user_cancel"
    ),
}


class ErrorCodeManager:
    """
    错误码管理器

    负责：
    - 提供错误码对应的延迟时间
    - 提供错误描述信息
    - 支持从配置文件加载自定义延迟
    - 区分云端模式和本地模式的不同处理
    """

    def __init__(self):
        self._configs = {k: ErrorConfig(**v.__dict__) for k, v in DEFAULT_ERROR_CONFIGS.items()}
        self._load_user_overrides()

    def _load_user_overrides(self):
        """从配置文件加载用户自定义的延迟设置"""
        try:
            from module.base.utils import load_variables_from_txt
            config = load_variables_from_txt()

            # 配置键到错误码的映射
            overrides = {
                'delay_success': ErrorCode.SUCCESS,
                'delay_no_target': ErrorCode.NO_TARGET,
                'delay_kicked': ErrorCode.KICKED,
                'delay_tuiliao': ErrorCode.GUILD_LEFT,
                'delay_invalid': ErrorCode.INVALID_ACCOUNT,
                'delay_error': ErrorCode.STUCK,
                'delay_time_limit': ErrorCode.ALREADY_FOSTERED,
                # 新增 4 个错误码映射
                'delay_fangka_error': ErrorCode.FANGKA_ERROR,
                'delay_wrong_server': ErrorCode.WRONG_SERVER,
                'delay_treasure_pavilion': ErrorCode.TREASURE_PAVILION,
                'delay_timeout': ErrorCode.TIMEOUT,
                # 放卡特定错误码映射
                'delay_fangka_no_card': ErrorCode.FANGKA_NO_CARD,
                'delay_fangka_over_high': ErrorCode.FANGKA_OVER_HIGH,
                'delay_fangka_over_low': ErrorCode.FANGKA_OVER_LOW,
                'delay_fangka_unload_fail': ErrorCode.FANGKA_UNLOAD_FAIL,
                'delay_fangka_ocr_fail': ErrorCode.FANGKA_OCR_FAIL,
                'delay_fangka_screenshot_fail': ErrorCode.FANGKA_SCREENSHOT_FAIL,
                'delay_fangka_check_error': ErrorCode.FANGKA_CHECK_ERROR,
                'delay_fangka_user_cancel': ErrorCode.FANGKA_USER_CANCEL,
            }

            for key, code in overrides.items():
                if key in config:
                    try:
                        new_delay = int(config[key])
                        if code in self._configs:
                            self._configs[code].delay_minutes = new_delay
                    except (ValueError, KeyError):
                        pass
        except Exception:
            pass  # 加载失败时使用默认值

    def get_config(self, code: int) -> ErrorConfig:
        """获取错误码配置"""
        try:
            error_code = ErrorCode(code)
            return self._configs.get(error_code, self._get_default_config(code))
        except ValueError:
            return self._get_default_config(code)

    def _get_default_config(self, code: int) -> ErrorConfig:
        """为未知错误码创建默认配置"""
        return ErrorConfig(
            code=code,
            delay_minutes=60,
            description_cn=f"未知错误{code}",
            description_en=f"code_{code}"
        )

    def get_delay_minutes(self, code: int, is_cloud_mode: bool = False) -> int:
        """
        获取错误码对应的延迟分钟数

        Args:
            code: 错误码
            is_cloud_mode: 是否为云端模式

        Returns:
            延迟分钟数
        """
        config = self.get_config(code)

        # 云端模式下退寮固定6小时
        if is_cloud_mode and code == ErrorCode.GUILD_LEFT:
            return 360

        return config.delay_minutes

    def get_error_message(self, code: int, lang: str = 'cn') -> str:
        """
        获取错误描述信息

        Args:
            code: 错误码
            lang: 语言 ('cn' 或 'en')

        Returns:
            错误描述字符串
        """
        config = self.get_config(code)
        return config.description_cn if lang == 'cn' else config.description_en

    def is_success(self, code: int) -> bool:
        """判断是否为成功状态"""
        return self.get_config(code).is_success

    def is_invalid(self, code: int) -> bool:
        """判断是否为账号失效状态"""
        return self.get_config(code).is_invalid

    def get_delay_timedelta(self, code: int, is_cloud_mode: bool = False) -> timedelta:
        """获取延迟时间的timedelta对象"""
        minutes = self.get_delay_minutes(code, is_cloud_mode)
        return timedelta(minutes=minutes)


# 全局单例
_error_code_manager: Optional[ErrorCodeManager] = None


def get_error_code_manager() -> ErrorCodeManager:
    """获取全局ErrorCodeManager实例"""
    global _error_code_manager
    if _error_code_manager is None:
        _error_code_manager = ErrorCodeManager()
    return _error_code_manager


def reset_error_code_manager():
    """重置全局实例（用于测试或重新加载配置）"""
    global _error_code_manager
    _error_code_manager = None
