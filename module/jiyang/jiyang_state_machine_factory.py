"""
寄养状态机工厂
用于创建和配置寄养状态机
"""
from module.jiyang.state_machine import JiyangStateMachine
from module.jiyang.jiyang_states import (
    InitState, StartingAppState, LoginState, SelectServerState,
    MainMenuState, EnteringJiejieState, JiejieMainState,
    EnteringJiyangState, JiyangListState, AnalyzingTargetsState,
    SelectingTargetState, ConfirmingJiyangState, JiyangSuccessState,
    JiyangFailedState, ErrorState, BlockedState, KickedOutState,
    CompletedState
)


def create_jiyang_state_machine() -> JiyangStateMachine:
    """创建并配置寄养状态机"""
    
    # 创建状态机
    machine = JiyangStateMachine()
    
    # 创建所有状态
    states = [
        InitState(),
        StartingAppState(),
        LoginState(),
        SelectServerState(),
        MainMenuState(),
        EnteringJiejieState(),
        JiejieMainState(),
        EnteringJiyangState(),
        JiyangListState(),
        AnalyzingTargetsState(),
        SelectingTargetState(),
        ConfirmingJiyangState(),
        JiyangSuccessState(),
        JiyangFailedState(),
        ErrorState(),
        BlockedState(),
        KickedOutState(),
        CompletedState()
    ]
    
    # 添加所有状态到状态机
    for state in states:
        machine.add_state(state)
    
    return machine


# 使用示例
def run_jiyang_with_state_machine(ji):
    """使用状态机运行寄养任务"""
    
    # 创建状态机
    machine = create_jiyang_state_machine()
    
    # 运行状态机
    result = machine.run(ji)
    
    return result