"""
任务状态定义模块
"""

from enum import Enum, auto
from typing import Dict, List, Optional


class TaskState(Enum):
    """任务执行状态枚举"""
    # 基础状态
    INIT = "初始化"
    PREPARING = "准备中"
    RUNNING = "执行中"
    SUCCESS = "成功"
    FAILED = "失败"
    TIMEOUT = "超时"
    CANCELLED = "取消"
    
    # 放卡任务专用状态
    FANGKA_START = "开始放卡"
    FANGKA_LOGIN = "登录游戏"
    FANGKA_NAVIGATE = "导航到结界"
    FANGKA_SELECT_CARD = "选择结界卡"
    FANGKA_ACTIVATE = "激活结界卡"
    FANGKA_COMPLETE = "放卡完成"


class TaskType(Enum):
    """任务类型枚举"""
    SCAN = "扫码任务"
    FOSTER = "寄养任务"  
    FANGKA = "放卡任务"


class FangkaState(Enum):
    """放卡任务详细状态"""
    INIT = "初始化"
    START_GAME = "启动游戏"
    WAIT_LOGIN = "等待登录"
    ENTER_JIYANG = "进入寄养"
    NAVIGATE_JIEJIE = "导航结界"
    OPEN_CARD_INTERFACE = "打开结界卡界面"
    SET_FILTER = "设置筛选条件" 
    SELECT_CARD_TYPE = "选择卡片类型"
    FIND_TARGET_CARD = "寻找目标卡片"
    OCR_RECOGNIZE = "OCR识别时间"
    ACTIVATE_CARD = "激活结界卡"
    CONFIRM_ACTIVATION = "确认激活"
    UPDATE_TIME = "更新任务时间"
    CLOSE_GAME = "关闭游戏"
    SUCCESS = "成功"
    FAILED = "失败"


class StateTransition:
    """状态转换管理器"""
    
    def __init__(self):
        # 定义允许的状态转换规则
        self.transitions: Dict[FangkaState, List[FangkaState]] = {
            FangkaState.INIT: [FangkaState.START_GAME],
            FangkaState.START_GAME: [FangkaState.WAIT_LOGIN, FangkaState.FAILED],
            FangkaState.WAIT_LOGIN: [FangkaState.ENTER_JIYANG, FangkaState.FAILED],
            FangkaState.ENTER_JIYANG: [FangkaState.NAVIGATE_JIEJIE, FangkaState.FAILED],
            FangkaState.NAVIGATE_JIEJIE: [FangkaState.OPEN_CARD_INTERFACE, FangkaState.ENTER_JIYANG],
            FangkaState.OPEN_CARD_INTERFACE: [FangkaState.SET_FILTER, FangkaState.NAVIGATE_JIEJIE],
            FangkaState.SET_FILTER: [FangkaState.SELECT_CARD_TYPE, FangkaState.OPEN_CARD_INTERFACE],
            FangkaState.SELECT_CARD_TYPE: [FangkaState.FIND_TARGET_CARD, FangkaState.SET_FILTER],
            FangkaState.FIND_TARGET_CARD: [FangkaState.OCR_RECOGNIZE, FangkaState.SELECT_CARD_TYPE],
            FangkaState.OCR_RECOGNIZE: [FangkaState.ACTIVATE_CARD, FangkaState.FIND_TARGET_CARD],
            FangkaState.ACTIVATE_CARD: [FangkaState.CONFIRM_ACTIVATION, FangkaState.OCR_RECOGNIZE],
            FangkaState.CONFIRM_ACTIVATION: [FangkaState.UPDATE_TIME, FangkaState.ACTIVATE_CARD],
            FangkaState.UPDATE_TIME: [FangkaState.CLOSE_GAME],
            FangkaState.CLOSE_GAME: [FangkaState.SUCCESS, FangkaState.FAILED],
            FangkaState.SUCCESS: [],
            FangkaState.FAILED: []
        }
    
    def can_transition(self, from_state: FangkaState, to_state: FangkaState) -> bool:
        """检查是否可以从一个状态转换到另一个状态"""
        return to_state in self.transitions.get(from_state, [])
    
    def get_possible_transitions(self, current_state: FangkaState) -> List[FangkaState]:
        """获取当前状态可能的转换目标"""
        return self.transitions.get(current_state, [])