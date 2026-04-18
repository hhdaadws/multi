"""
设备状态管理器 - 解决全局状态共享导致的设备同步问题

问题：jiyang.py中的全局变量被所有设备共享，导致:
1. blocked, tag_exit, listss 等状态同步
2. queue队列共享导致模板匹配状态同步  
3. rewards, ids 等业务状态混乱

解决：为每个设备创建独立的状态空间
"""

import threading
from collections import deque
from typing import Dict, Any, Optional
from dataclasses import dataclass, field


@dataclass
class DeviceGameState:
    """单个设备的游戏状态"""
    device_id: str
    
    # 原jiyang.py全局变量
    blocked: bool = False
    tag_exit: Optional[bool] = None
    listss: Optional[Any] = None
    rewards: Optional[Any] = None  
    ids: Optional[Any] = None
    times: int = 0
    xiufu: Optional[Any] = None
    
    # 设备特定的队列
    queue: Optional['CustomQueue'] = field(default=None, init=False)
    
    def __post_init__(self):
        """初始化后处理"""
        if self.queue is None:
            # 为每个设备创建独立的队列
            from module.jiyang.jiyang import CustomQueue, close_yys_pull_info
            self.queue = CustomQueue(callback=close_yys_pull_info)


class DeviceStateManager:
    """设备状态管理器"""
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance
    
    def __init__(self):
        if hasattr(self, '_initialized'):
            return
        
        self._device_states: Dict[str, DeviceGameState] = {}
        self._state_lock = threading.RLock()
        self._initialized = True
    
    def get_device_state(self, device_id: str) -> DeviceGameState:
        """获取设备状态，不存在则创建"""
        with self._state_lock:
            if device_id not in self._device_states:
                self._device_states[device_id] = DeviceGameState(device_id=device_id)
            return self._device_states[device_id]
    
    def get_current_device_state(self) -> DeviceGameState:
        """获取当前设备的状态"""
        try:
            from module.base.method.adb import get_current_adb_device
            device_id = get_current_adb_device()
            return self.get_device_state(device_id)
        except:
            return self.get_device_state("default")
    
    def clear_device_state(self, device_id: str):
        """清理设备状态"""
        with self._state_lock:
            if device_id in self._device_states:
                del self._device_states[device_id]
    
    def reset_all_states(self):
        """重置所有设备状态"""
        with self._state_lock:
            self._device_states.clear()
    
    def get_state_summary(self) -> Dict[str, Dict[str, Any]]:
        """获取所有设备状态摘要（用于调试）"""
        with self._state_lock:
            summary = {}
            for device_id, state in self._device_states.items():
                summary[device_id] = {
                    'blocked': state.blocked,
                    'tag_exit': state.tag_exit,
                    'times': state.times,
                    'has_queue': state.queue is not None,
                    'queue_length': len(state.queue.queue) if state.queue else 0
                }
            return summary


# 全局管理器实例
_device_state_manager = None
_manager_lock = threading.Lock()


def get_device_state_manager() -> DeviceStateManager:
    """获取设备状态管理器单例"""
    global _device_state_manager
    if _device_state_manager is None:
        with _manager_lock:
            if _device_state_manager is None:
                _device_state_manager = DeviceStateManager()
    return _device_state_manager


# 便捷函数 - 替换jiyang.py中的全局变量访问
def get_current_state() -> DeviceGameState:
    """获取当前设备的游戏状态"""
    return get_device_state_manager().get_current_device_state()


def get_blocked() -> bool:
    """获取当前设备的blocked状态"""
    return get_current_state().blocked


def set_blocked(value: bool):
    """设置当前设备的blocked状态"""
    get_current_state().blocked = value


def get_tag_exit() -> Optional[bool]:
    """获取当前设备的tag_exit状态"""
    return get_current_state().tag_exit


def set_tag_exit(value: Optional[bool]):
    """设置当前设备的tag_exit状态"""
    get_current_state().tag_exit = value


def get_queue():
    """获取当前设备的队列"""
    return get_current_state().queue


def get_times() -> int:
    """获取当前设备的times"""
    return get_current_state().times


def set_times(value: int):
    """设置当前设备的times"""
    get_current_state().times = value


def increment_times():
    """增加当前设备的times"""
    state = get_current_state()
    state.times += 1
    return state.times


# 其他状态的便捷访问函数
def get_listss():
    return get_current_state().listss

def set_listss(value):
    get_current_state().listss = value

def get_rewards():
    return get_current_state().rewards

def set_rewards(value):
    get_current_state().rewards = value

def get_ids():
    return get_current_state().ids

def set_ids(value):
    get_current_state().ids = value

def get_xiufu():
    return get_current_state().xiufu

def set_xiufu(value):
    get_current_state().xiufu = value