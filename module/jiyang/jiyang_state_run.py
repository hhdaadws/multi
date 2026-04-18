"""
使用状态机运行寄养任务
这是jiyang.py的状态机版本
"""
from module.jiyang.jiyang_state_machine_factory import create_jiyang_state_machine
from module.base.logger_manager import logger


def run(ji):
    """
    使用状态机运行寄养任务
    
    Args:
        ji: 寄养任务对象，包含以下属性：
            - id: 账号ID
            - server: 服务器
            - name: 角色名
            - mode: 寄养模式 ("体力优先"/"勾玉优先" 等)
            - xiufu: 是否修复
            - 其他配置...
    
    Returns:
        int: 执行结果
            0 - 寄养成功
            1 - 寄养失败
            2 - 被挤号
            20 - 已寄养
            3000 - 卡住
        tuple: (结果码, time_img) 如果成功且有时间截图
    """
    logger.info("=" * 60)
    logger.info(f"开始执行寄养任务 - 账号: {ji.id}, 服务器: {ji.server}")
    logger.info(f"模式: {getattr(ji, 'mode', '默认')}")
    logger.info("=" * 60)
    
    try:
        # 创建状态机
        machine = create_jiyang_state_machine()
        
        # 运行状态机
        result = machine.run(ji)
        
        # 检查是否有时间截图需要返回
        if result == 20 and hasattr(machine.context, 'time_img'):
            return result, machine.context.time_img
        
        return result
        
    except Exception as e:
        logger.error(f"寄养任务执行失败: {e}")
        import traceback
        traceback.print_exc()
        return 1


# 保持与原有代码的兼容性
# 导入原有的辅助函数，以便其他模块调用
from module.jiyang.jiyang import (
    check_three_chars_in_string,
    check_three_chars_in_string_3, 
    check_three_chars_in_string_6,
    sort_by_rewards,
    save_screenshot,
    upload_img_saoma,
    pull_userdata_id,
    adb_delete_folder,
    check_login_data_integrity,
    find_target,
    start
)


# 如果需要，可以在这里添加一些调试功能
def run_with_debug(ji, debug=True):
    """带调试信息的运行方法"""
    if debug:
        logger.setLevel("DEBUG")
    
    result = run(ji)
    
    if debug:
        logger.setLevel("INFO")
    
    return result