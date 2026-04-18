"""
扫码登录状态机
实现阴阳师游戏的自动扫码登录流程
"""

import time
import requests
import threading
from enum import Enum
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, Callable
from module.base.logger_manager import logger
from module.base.method.adb import screenshot, tap, screenshot_area
from module.base.utils import generate_normal_point
from module.jiyang.jiyang import (
    close_yys, start_yys, start_yys1, start_yys_jian_rong, 
    save_screenshot, delete_folder_if_exists, adb_delete_folder,
    upload_img_saoma, pull_userdata_id
)


class SaomaState(Enum):
    """扫码状态枚举"""
    INIT = "初始化"
    STARTING_GAME = "启动游戏"
    FINDING_LOGIN_ENTRY = "寻找登录入口" 
    DETECTING_QR_CODE = "检测二维码"
    UPLOADING_QR_CODE = "上传二维码"
    SELECTING_SYSTEM = "选择系统"
    SELECTING_SERVER = "选择服务器"
    WAITING_ADMIN_CHOICE = "等待管理员选择"
    CONFIRMING_LOGIN = "确认登录"
    LOGIN_SUCCESS = "登录成功"
    LOGIN_FAILED = "登录失败"
    ERROR = "出现错误"
    TIMEOUT = "超时"


# 状态机状态到API步骤状态的映射
def map_state_machine_to_api_step(state: SaomaState) -> str:
    """
    将状态机状态映射为API文档中定义的步骤状态
    
    Args:
        state: 状态机状态
        
    Returns:
        str: API步骤状态
    """
    mapping = {
        SaomaState.INIT: "scan_acquired",
        SaomaState.STARTING_GAME: "scan_acquired", 
        SaomaState.FINDING_LOGIN_ENTRY: "scan_acquired",
        SaomaState.DETECTING_QR_CODE: "waiting_scan",
        SaomaState.UPLOADING_QR_CODE: "show_qr",
        SaomaState.SELECTING_SYSTEM: "waiting_platform",
        SaomaState.SELECTING_SERVER: "platform_selected", 
        SaomaState.WAITING_ADMIN_CHOICE: "waiting_region_screenshot",
        SaomaState.CONFIRMING_LOGIN: "show_region_selection",
        SaomaState.LOGIN_SUCCESS: "completed",
        SaomaState.LOGIN_FAILED: "failed",
        SaomaState.ERROR: "failed",
        SaomaState.TIMEOUT: "failed"
    }
    return mapping.get(state, "scan_acquired")


# API步骤状态到状态机状态的映射
def map_api_step_to_state_machine(step: str) -> Optional[SaomaState]:
    """
    将API步骤状态映射为状态机状态
    
    Args:
        step: API步骤状态
        
    Returns:
        Optional[SaomaState]: 对应的状态机状态，如果没有匹配返回None
    """
    mapping = {
        "scan_acquired": SaomaState.INIT,
        "waiting_scan": SaomaState.DETECTING_QR_CODE,
        "show_qr": SaomaState.UPLOADING_QR_CODE,
        "scanned": SaomaState.SELECTING_SYSTEM,
        "waiting_platform": SaomaState.SELECTING_SYSTEM,
        "platform_selected": SaomaState.SELECTING_SERVER,
        "waiting_region_screenshot": SaomaState.WAITING_ADMIN_CHOICE,
        "show_region_selection": SaomaState.CONFIRMING_LOGIN,
        "region_selected": SaomaState.CONFIRMING_LOGIN,
        "waiting_role_choice": SaomaState.CONFIRMING_LOGIN,
        "show_role_selection": SaomaState.CONFIRMING_LOGIN,
        "role_selected": SaomaState.CONFIRMING_LOGIN,
        "completed": SaomaState.LOGIN_SUCCESS,
        "failed": SaomaState.LOGIN_FAILED
    }
    return mapping.get(step)


@dataclass
class SaomaContext:
    """扫码状态机上下文"""
    task: Any  # 任务对象
    current_state: SaomaState = SaomaState.INIT
    retry_count: int = 0
    max_retries: int = 0  # 不重试
    timeout_seconds: int = 300  # 5分钟超时
    start_time: float = field(default_factory=time.time)
    
    # 扫码相关数据
    qr_code_detected: bool = False
    qr_code_image: Optional[Any] = None
    system_selected: bool = False
    server_selected: bool = False
    admin_choice: Optional[int] = None
    
    # 网络配置
    base_url: str = ""
    admin_code: str = ""
    
    # 错误信息
    error_message: str = ""
    
    def is_timeout(self) -> bool:
        """检查是否超时"""
        return time.time() - self.start_time > self.timeout_seconds
    
    def reset_retry(self):
        """重置重试计数"""
        self.retry_count = 0


class SaomaStateBase(ABC):
    """扫码状态基类"""
    
    def __init__(self, state: SaomaState):
        self.state = state
        self.transitions: Dict[Callable[[SaomaContext], bool], SaomaState] = {}
    
    def add_transition(self, condition: Callable[[SaomaContext], bool], next_state: SaomaState):
        """添加状态转换条件"""
        self.transitions[condition] = next_state
    
    @abstractmethod
    def enter(self, context: SaomaContext):
        """进入状态时执行"""
        pass
    
    @abstractmethod
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        """执行状态逻辑，返回下一个状态（如果有）"""
        pass
    
    @abstractmethod
    def exit(self, context: SaomaContext):
        """退出状态时执行"""
        pass
    
    def check_transitions(self, context: SaomaContext) -> Optional[SaomaState]:
        """检查状态转换条件"""
        for condition, next_state in self.transitions.items():
            if condition(context):
                return next_state
        return None


class SaomaStateMachine:
    """扫码状态机主类"""
    
    def __init__(self):
        self.states: Dict[SaomaState, SaomaStateBase] = {}
        self.context: Optional[SaomaContext] = None
        self.running = False
    
    def add_state(self, state: SaomaStateBase):
        """添加状态"""
        self.states[state.state] = state
    
    def run(self, task) -> int:
        """
        运行扫码状态机
        
        Returns:
            int: 执行结果
                0 - 登录成功
                1 - 登录失败
                2 - 被挤号
                3000 - 出现错误
        """
        logger.info("=== 开始扫码登录状态机 ===")
        
        # 初始化上下文
        self.context = SaomaContext(task=task)
        
        # 从配置加载网络参数
        try:
            from module.base.utils import load_variables_from_txt
            config = load_variables_from_txt()
            self.context.base_url = config.get('base_url', '')
            self.context.admin_code = config.get('admin_code', '')
        except Exception as e:
            logger.error(f"加载配置失败: {e}")
            return 3000
        
        self.running = True
        
        try:
            while self.running:
                current_state_obj = self.states.get(self.context.current_state)
                if not current_state_obj:
                    logger.error(f"未找到状态: {self.context.current_state}")
                    return 3000
                
                logger.info(f"当前状态: {self.context.current_state.value}")
                
                # 检查超时
                if self.context.is_timeout():
                    logger.error("扫码登录超时")
                    self.context.current_state = SaomaState.TIMEOUT
                    return 3000
                
                # 进入状态
                current_state_obj.enter(self.context)
                
                # 执行状态逻辑
                next_state = current_state_obj.execute(self.context)
                
                # 检查状态转换
                if next_state is None:
                    next_state = current_state_obj.check_transitions(self.context)
                
                # 退出当前状态
                current_state_obj.exit(self.context)
                
                # 处理状态转换
                if next_state:
                    logger.info(f"状态转换: {self.context.current_state.value} -> {next_state.value}")
                    self.context.current_state = next_state
                
                # 检查终止条件
                if self.context.current_state == SaomaState.LOGIN_SUCCESS:
                    return 0
                elif self.context.current_state == SaomaState.LOGIN_FAILED:
                    return 1
                elif self.context.current_state in [SaomaState.ERROR, SaomaState.TIMEOUT]:
                    return 3000
                
                # 短暂休眠
                time.sleep(0.5)
                
        except Exception as e:
            logger.error(f"扫码状态机执行出错: {e}")
            import traceback
            traceback.print_exc()
            return 3000
        
        finally:
            self.running = False
    
    def stop(self):
        """停止状态机"""
        self.running = False


# 全局条件函数
def is_game_started(context: SaomaContext) -> bool:
    """检查游戏是否已启动"""
    return True  # 需要实现具体检测逻辑

def is_qr_code_detected(context: SaomaContext) -> bool:
    """检查是否检测到二维码"""
    return context.qr_code_detected

def is_system_selected(context: SaomaContext) -> bool:
    """检查是否已选择系统"""
    return context.system_selected

def is_server_selected(context: SaomaContext) -> bool:
    """检查是否已选择服务器"""
    return context.server_selected

def has_admin_choice(context: SaomaContext) -> bool:
    """检查是否收到管理员选择"""
    return context.admin_choice is not None

def is_retry_exceeded(context: SaomaContext) -> bool:
    """检查重试次数是否超限"""
    return context.retry_count >= context.max_retries


if __name__ == "__main__":
    # 测试代码
    print("扫码状态机架构创建完成")