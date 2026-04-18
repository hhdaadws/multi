"""
寄养功能配置
用于控制使用状态机版本或传统版本
"""

# 从配置文件读取是否使用状态机版本
def _get_use_state_machine():
    try:
        from module.base.utils import load_variables_from_txt
        variables = load_variables_from_txt()
        use_state_machine = variables.get('use_state_machine', 'False')
        return use_state_machine == 'True'
    except:
        return False

# 是否使用状态机版本
USE_STATE_MACHINE = _get_use_state_machine()

# 状态机配置
STATE_MACHINE_CONFIG = {
    # 状态超时时间（秒）
    "state_timeout": 300,  # 5分钟
    
    # 最大重试次数
    "max_retries": 3,
    
    # 调试模式
    "debug": False,
    
    # 状态转换延迟（秒）
    "transition_delay": 0.5,
}


def get_run_function():
    """
    获取run函数
    根据配置返回状态机版本或传统版本
    """
    if USE_STATE_MACHINE:
        from module.jiyang.jiyang_state_run import run
        print("使用状态机版本的寄养功能")
    else:
        from module.jiyang.jiyang import run
        print("使用传统版本的寄养功能")
    
    return run