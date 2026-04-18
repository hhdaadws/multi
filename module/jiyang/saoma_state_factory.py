"""
扫码状态机工厂
用于创建和配置完整的扫码状态机
"""

from module.jiyang.saoma_state_machine import SaomaStateMachine
from module.jiyang.saoma_states import (
    InitState,
    StartingGameState, 
    FindingLoginEntryState,
    DetectingQRCodeState,
    UploadingQRCodeState,
    SelectingSystemState,
    SelectingServerState,
    WaitingAdminChoiceState,
    ConfirmingLoginState,
    LoginSuccessState,
    LoginFailedState,
    ErrorState,
    TimeoutState
)


def create_saoma_state_machine() -> SaomaStateMachine:
    """
    创建并配置完整的扫码状态机
    
    Returns:
        SaomaStateMachine: 配置好的扫码状态机实例
    """
    # 创建状态机
    machine = SaomaStateMachine()
    
    # 创建所有状态实例
    states = [
        InitState(),
        StartingGameState(),
        FindingLoginEntryState(),
        DetectingQRCodeState(),
        UploadingQRCodeState(),
        SelectingSystemState(),
        SelectingServerState(),
        WaitingAdminChoiceState(),
        ConfirmingLoginState(),
        LoginSuccessState(),
        LoginFailedState(),
        ErrorState(),
        TimeoutState()
    ]
    
    # 将状态添加到状态机
    for state in states:
        machine.add_state(state)
    
    return machine


def run_saoma_with_state_machine(task) -> int:
    """
    使用状态机运行扫码登录流程
    
    Args:
        task: 任务对象，包含用户ID、系统类型等信息
        
    Returns:
        int: 执行结果
            0 - 登录成功
            1 - 登录失败  
            2 - 被挤号
            3000 - 出现错误
    """
    machine = create_saoma_state_machine()
    return machine.run(task)


if __name__ == "__main__":
    # 测试状态机创建
    machine = create_saoma_state_machine()
    print(f"✅ 扫码状态机创建成功，包含 {len(machine.states)} 个状态")
    
    # 打印所有状态
    print("\n📋 状态列表:")
    for state_enum, state_obj in machine.states.items():
        print(f"  • {state_enum.value}")
    
    print("\n🚀 扫码状态机已准备就绪!")