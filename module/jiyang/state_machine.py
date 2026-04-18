"""
寄养功能状态机实现
"""
from enum import Enum, auto
from abc import ABC, abstractmethod
import logging
from typing import Optional, Dict, Any, Callable
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger(__name__)


class JiyangState(Enum):
    """寄养状态枚举"""
    # 初始化状态
    INIT = auto()
    
    # 启动和登录状态
    STARTING_APP = auto()
    LOGIN = auto()
    SELECT_SERVER = auto()
    
    # 主界面导航状态
    MAIN_MENU = auto()
    ENTERING_JIEJIE = auto()
    
    # 寄养准备状态
    JIEJIE_MAIN = auto()
    ENTERING_JIYANG = auto()
    
    # 寄养执行状态
    JIYANG_LIST = auto()
    ANALYZING_TARGETS = auto()
    SELECTING_TARGET = auto()
    CONFIRMING_JIYANG = auto()
    
    # 结果状态
    JIYANG_SUCCESS = auto()
    JIYANG_FAILED = auto()
    
    # 异常状态
    ERROR = auto()
    BLOCKED = auto()
    KICKED_OUT = auto()
    
    # 结束状态
    COMPLETED = auto()


@dataclass
class StateContext:
    """状态上下文，存储状态机运行时的数据"""
    ji: Any  # 寄养任务对象
    current_screenshot: Optional[Any] = None
    targets: list = None
    selected_target: Optional[Dict] = None
    error_message: str = ""
    retry_count: int = 0
    max_retries: int = 3
    start_time: datetime = None
    queue: Any = None  # 队列对象
    ids: list = None  # 寄养ID列表
    rewards: list = None  # 奖励列表
    sorted_ids_rewards: list = None  # 排序后的ID和奖励
    tag_exit: bool = True  # 退出标志
    jiyang_confirmed: bool = False  # 是否已确认寄养
    state_enter_time: datetime = None  # 进入当前状态的时间
    i: int = 0  # 计数器
    blocked: bool = False  # 是否被阻塞
    time_img: Any = None  # 时间截图
    
    def __post_init__(self):
        if self.targets is None:
            self.targets = []
        if self.start_time is None:
            self.start_time = datetime.now()
        if self.ids is None:
            self.ids = []
        if self.rewards is None:
            self.rewards = []
        if self.sorted_ids_rewards is None:
            self.sorted_ids_rewards = []
        if self.queue is None:
            from collections import deque
            self.queue = deque(maxlen=20)


class State(ABC):
    """状态基类"""
    
    def __init__(self, name: JiyangState):
        self.name = name
        self.transitions = {}
        
    @abstractmethod
    def enter(self, context: StateContext) -> None:
        """进入状态时执行的操作"""
        pass
        
    @abstractmethod
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        """执行状态逻辑，返回下一个状态"""
        pass
        
    @abstractmethod
    def exit(self, context: StateContext) -> None:
        """退出状态时执行的操作"""
        pass
        
    def add_transition(self, condition: Callable, next_state: JiyangState):
        """添加状态转换条件"""
        self.transitions[condition] = next_state
        
    def get_next_state(self, context: StateContext) -> Optional[JiyangState]:
        """根据条件获取下一个状态"""
        for condition, next_state in self.transitions.items():
            if condition(context):
                return next_state
        return None


class JiyangStateMachine:
    """寄养状态机"""
    
    def __init__(self):
        self.states: Dict[JiyangState, State] = {}
        self.current_state: Optional[State] = None
        self.context: Optional[StateContext] = None
        self.state_history = []
        
    def add_state(self, state: State):
        """添加状态"""
        self.states[state.name] = state
        
    def set_initial_state(self, state_name: JiyangState):
        """设置初始状态"""
        if state_name in self.states:
            self.current_state = self.states[state_name]
        else:
            raise ValueError(f"State {state_name} not found")
            
    def run(self, ji: Any) -> Any:
        """运行状态机"""
        # 初始化上下文
        self.context = StateContext(ji=ji)
        
        # 设置初始状态
        self.set_initial_state(JiyangState.INIT)
        
        # 进入初始状态
        self.current_state.enter(self.context)
        self.state_history.append(self.current_state.name)
        
        # 状态机主循环
        while self.current_state.name not in [JiyangState.COMPLETED, JiyangState.ERROR]:
            try:
                # 执行当前状态
                logger.info(f"执行状态: {self.current_state.name}")
                next_state_name = self.current_state.execute(self.context)
                
                # 如果execute返回了下一个状态，使用它
                if next_state_name is None:
                    # 否则根据条件判断下一个状态
                    next_state_name = self.current_state.get_next_state(self.context)
                
                # 状态转换
                if next_state_name and next_state_name != self.current_state.name:
                    self.transition_to(next_state_name)
                    
            except Exception as e:
                logger.error(f"状态机执行错误: {e}")
                self.context.error_message = str(e)
                self.transition_to(JiyangState.ERROR)
                
        # 返回执行结果
        return self._get_result()
        
    def transition_to(self, state_name: JiyangState):
        """状态转换"""
        if state_name not in self.states:
            raise ValueError(f"State {state_name} not found")
            
        # 退出当前状态
        self.current_state.exit(self.context)
        
        # 切换到新状态
        self.current_state = self.states[state_name]
        self.state_history.append(state_name)
        
        # 记录进入状态的时间
        self.context.state_enter_time = datetime.now()
        
        # 进入新状态
        self.current_state.enter(self.context)
        
        logger.info(f"状态转换: {self.state_history[-2].name} -> {state_name.name}")
        
    def _get_result(self) -> Any:
        """根据最终状态返回结果"""
        if self.current_state.name == JiyangState.COMPLETED:
            # 检查最终是从哪个状态来的
            if len(self.state_history) >= 2:
                prev_state = self.state_history[-2]
                if prev_state == JiyangState.JIYANG_SUCCESS:
                    # 如果有时间截图，返回元组
                    if hasattr(self.context, 'time_img'):
                        return 20, self.context.time_img
                    return 0  # 成功
                elif prev_state == JiyangState.JIYANG_FAILED:
                    return 1  # 失败
                elif prev_state == JiyangState.KICKED_OUT:
                    return 2  # 被挤号
                elif prev_state == JiyangState.BLOCKED:
                    return 3000  # 卡住
            
            # 默认返回
            if self.context.jiyang_confirmed:
                return 0  # 成功
            else:
                return 20  # 已寄养
        elif self.current_state.name == JiyangState.KICKED_OUT:
            return 2  # 被挤号
        elif self.current_state.name == JiyangState.BLOCKED:
            return 3000  # 卡住
        elif self.current_state.name == JiyangState.ERROR:
            return 1  # 错误
        else:
            return 1  # 失败


# 状态条件函数
def is_app_running(context: StateContext) -> bool:
    """检查应用是否在运行"""
    from module.base.method.adb import check_yys_running
    return check_yys_running()

def is_logged_in(context: StateContext) -> bool:
    """检查是否已登录"""
    from module.base.method.adb import screenshot
    from module.jiyang.asserts import enter1, enter2, jiejie, liao
    
    if context.current_screenshot is None:
        context.current_screenshot = screenshot()
    
    image = context.current_screenshot
    # 如果能看到这些界面元素，说明已经登录
    return any([
        jiejie.appeear_on(image, context.queue),
        liao.appeear_on(image, context.queue),
        not (enter1.appeear_on(image, context.queue) or enter2.appeear_on(image, context.queue))
    ])

def is_in_correct_server(context: StateContext) -> bool:
    """检查是否在正确的服务器"""
    # 暂时简化处理，后续可以加入服务器验证
    return True

def is_kicked_out(context: StateContext) -> bool:
    """检查是否被挤号 - 使用模板匹配替代OCR"""
    from module.base.method.adb import screenshot
    from module.jiyang.asserts import jihao, jihao_1, queue
    
    img = screenshot()
    if hasattr(jihao, 'appeear_on') and jihao.appeear_on(img, queue):
        logger.info("检测到挤号界面")
        return True
    return False

def is_blocked(context: StateContext) -> bool:
    """检查是否卡住"""
    # 检查是否超时
    from datetime import datetime, timedelta
    
    # 如果在同一个状态超过5分钟，认为卡住了
    if hasattr(context, 'state_enter_time') and context.state_enter_time:
        if datetime.now() - context.state_enter_time > timedelta(minutes=5):
            return True
    
    # 检查是否设置了blocked标志
    if hasattr(context, 'blocked'):
        return context.blocked
    
    return False

def has_jiyang_targets(context: StateContext) -> bool:
    """检查是否有寄养目标"""
    return len(context.targets) > 0

def is_jiyang_completed(context: StateContext) -> bool:
    """检查寄养是否完成"""
    from module.base.method.adb import screenshot
    from module.jiyang.asserts import jiyang, tag_exit
    
    image = screenshot()
    # 如果回到了寄养界面且tag_exit为False，说明寄养完成
    if hasattr(context, 'jiyang_confirmed') and context.jiyang_confirmed:
        if jiyang.appeear_on(image, context.queue):
            return True
    return False