"""
寄养功能的具体状态实现
"""
from typing import Optional
import time
from module.jiyang.state_machine import (
    State, StateContext, JiyangState, 
    is_app_running, is_logged_in, is_in_correct_server,
    is_kicked_out, is_blocked, has_jiyang_targets, is_jiyang_completed
)
from module.base.method.adb import screenshot, tap, screenshot_area
from module.base.utils import generate_normal_point
from module.jiyang.asserts import *
from module.base.logger_manager import logger
from module.jiyang.jiyang import (
    check_three_chars_in_string, check_three_chars_in_string_3,
    check_three_chars_in_string_6, sort_by_rewards,
    save_screenshot, pull_userdata_id, adb_delete_folder,
    check_login_data_integrity
)
from module.jiyang.asserts import (
    ying, enter1, enter2, accept, accept1, wy,
    jiejie, jiyang, liao, liao1, liao2, liao3, liao4,
    tag, tag5, tag6, tag7, enter_jiejie, aal,
    sure, sure2, quxiao, cha, jiacheng,
    yizhanyong, weigongkai, tag3, enter
)
import os


class InitState(State):
    """初始化状态"""
    
    def __init__(self):
        super().__init__(JiyangState.INIT)
        # 添加状态转换
        self.add_transition(lambda ctx: True, JiyangState.STARTING_APP)
        
    def enter(self, context: StateContext):
        logger.info("进入初始化状态")
        # 清空队列
        context.queue.clear()
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        logger.info("执行初始化")
        # 初始化必要的变量
        context.retry_count = 0
        context.targets = []
        context.ids = []
        context.rewards = []
        context.sorted_ids_rewards = []
        context.tag_exit = True
        context.i = 0
        
        # 检查登录数据完整性
        xiufu = context.ji.xiufu if hasattr(context.ji, 'xiufu') else '是'
        check_login_data_integrity(context.ji.id, xiufu)
        
        return JiyangState.STARTING_APP
        
    def exit(self, context: StateContext):
        logger.info("退出初始化状态")


class StartingAppState(State):
    """启动应用状态"""
    
    def __init__(self):
        super().__init__(JiyangState.STARTING_APP)
        self.add_transition(is_app_running, JiyangState.LOGIN)
        self.add_transition(is_blocked, JiyangState.BLOCKED)
        
    def enter(self, context: StateContext):
        logger.info("进入启动应用状态")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        logger.info("启动应用")
        # TODO: 实现启动应用逻辑
        from module.base.method.adb import start_yys, check_yys_running
        
        if not check_yys_running():
            start_yys()
            time.sleep(5)
            
        # 检查是否启动成功
        context.current_screenshot = screenshot()
        return None  # 让状态机根据条件自动判断下一个状态
        
    def exit(self, context: StateContext):
        logger.info("应用启动完成")


class LoginState(State):
    """登录状态"""
    
    def __init__(self):
        super().__init__(JiyangState.LOGIN)
        self.add_transition(is_logged_in, JiyangState.SELECT_SERVER)
        self.add_transition(is_kicked_out, JiyangState.KICKED_OUT)
        self.add_transition(is_blocked, JiyangState.BLOCKED)
        
    def enter(self, context: StateContext):
        logger.info("进入登录状态")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        logger.info("执行登录")
        image = screenshot()
        
        # 检查是否被挤号
        if wy.appeear_on(image, context.queue):
            logger.info("信息非正常失效")
            context.error_message = "登录信息失效"
            return JiyangState.ERROR
            
        # 查找并点击樱之华图标
        if ying.appeear_on(image, context.queue):
            points = generate_normal_point(50, 270, 60, 500)
            tap(points[0], points[1])
            logger.info("找到樱之华图标")
            time.sleep(2)
            
        # 处理确认按钮
        if enter1.appeear_on(image, context.queue):
            points = generate_normal_point(540, 440, 533, 461)
            tap(points[0], points[1])
            time.sleep(3)
            return None
            
        # 处理接受按钮
        if accept1.appeear_on_then_click(image, context.queue):
            time.sleep(1)
            return None
            
        if accept.appeear_on_then_click(image, context.queue):
            time.sleep(1)
            return None
            
        # 检查是否需要选择服务器
        if enter2.appeear_on(image, context.queue):
            logger.info("需要选择服务器")
            return JiyangState.SELECT_SERVER
            
        # 如果已经在游戏主界面
        if liao.appeear_on(image, context.queue) or jiejie.appeear_on(image, context.queue):
            return JiyangState.MAIN_MENU
            
        # 否则继续尝试登录
        points = generate_normal_point(100, 100, 860, 300)
        tap(points[0], points[1])
        time.sleep(2)
        context.queue.append(5)
            
        return None
        
    def exit(self, context: StateContext):
        logger.info("登录完成")


class SelectServerState(State):
    """选择服务器状态"""
    
    def __init__(self):
        super().__init__(JiyangState.SELECT_SERVER)
        self.add_transition(is_in_correct_server, JiyangState.MAIN_MENU)
        self.add_transition(is_kicked_out, JiyangState.KICKED_OUT)
        self.add_transition(is_blocked, JiyangState.BLOCKED)
        
    def enter(self, context: StateContext):
        logger.info("进入选择服务器状态")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        logger.info("选择服务器")
        image = screenshot()
        
        # 点击进入游戏
        if enter2.appeear_on(image, queue):
            logger.info("找到enter2，点击进入")
            # 这里应该添加服务器验证逻辑
            return JiyangState.MAIN_MENU
            
        return None
        
    def exit(self, context: StateContext):
        logger.info("服务器选择完成")


class MainMenuState(State):
    """主菜单状态"""
    
    def __init__(self):
        super().__init__(JiyangState.MAIN_MENU)
        self.add_transition(lambda ctx: True, JiyangState.ENTERING_JIEJIE)
        
    def enter(self, context: StateContext):
        logger.info("进入主菜单状态")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        logger.info("在主菜单，准备进入结界")
        time.sleep(2)
        
        # 点击进入结界区域
        points = generate_normal_point(700, 170, 900, 200)
        tap(points[0], points[1])
        time.sleep(5)
        
        return JiyangState.ENTERING_JIEJIE
        
    def exit(self, context: StateContext):
        logger.info("离开主菜单")


class EnteringJiejieState(State):
    """进入结界状态"""
    
    def __init__(self):
        super().__init__(JiyangState.ENTERING_JIEJIE)
        self.add_transition(lambda ctx: True, JiyangState.JIEJIE_MAIN)
        
    def enter(self, context: StateContext):
        logger.info("进入结界中")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        image = screenshot()
        
        # 处理各种弹窗
        if tag7.appeear_on_then_click(image, context.queue):
            time.sleep(1)
            return None
            
        # 处理取消按钮
        if quxiao.appeear_on(image, context.queue):
            points = generate_normal_point(310, 332, 420, 389)
            tap(points[0], points[1])
            time.sleep(1)
            return None
            
        # 检查是否被挤号 - 使用模板匹配替代OCR
        img = screenshot()
        if hasattr(jihao, 'appeear_on') and jihao.appeear_on(img, queue):
            if hasattr(jihao_1, 'appeear_on') and jihao_1.appeear_on(img, queue):
                logger.info("检测到挤号，使用模板匹配")
                if hasattr(jihao_1, 'appeear_on_then_click') and jihao_1.appeear_on_then_click(img, queue):
                logger.info("被挤号")
                return JiyangState.KICKED_OUT
            if check_three_chars_in_string_6("是否继续刚才的战斗？", text[0]):
                points = generate_normal_point(355, 294, 455, 334)
                tap(points[0], points[1])
                time.sleep(1)
                return None
            if check_three_chars_in_string_3("闭的加成？", text[0]):
                points = generate_normal_point(355, 294, 455, 334)
                tap(points[0], points[1])
                time.sleep(1)
                return None
                
        # 处理其他UI元素
        if tag5.appeear_on_then_click(screenshot_area((0, 0, 560, 940)), context.queue):
            time.sleep(1)
            return None
            
        if enter1.appeear_on_then_click(image, context.queue):
            points = generate_normal_point(540, 440, 533, 461)
            tap(points[0], points[1])
            time.sleep(1)
            return None
            
        if cha.appeear_on_then_click(image, context.queue):
            time.sleep(1)
            return None
            
        # 处理聊天相关
        for liao_button in [liao, liao1, liao2, liao3, liao4, tag6]:
            if liao_button.appeear_on_then_click(image, context.queue):
                time.sleep(1)
                return None
                
        # 检查是否已在结界主界面
        if jiejie.appeear_on(image, context.queue):
            return JiyangState.JIEJIE_MAIN
            
        # 处理加成界面
        if not liao.appeear_on(image, context.queue) and jiacheng.appeear_on(image, context.queue):
            point = generate_normal_point(940, 520, 960, 540)
            tap(point[0], point[1])
            time.sleep(5)
            
        return None
        
    def exit(self, context: StateContext):
        logger.info("已进入结界")


class JiejieMainState(State):
    """结界主界面状态"""
    
    def __init__(self):
        super().__init__(JiyangState.JIEJIE_MAIN)
        self.add_transition(lambda ctx: True, JiyangState.ENTERING_JIYANG)
        
    def enter(self, context: StateContext):
        logger.info("在结界主界面")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        image = screenshot()
        
        # 点击寄养按钮
        if jiyang.appeear_on_then_click(image, queue):
            logger.info("点击寄养按钮")
            time.sleep(2)
            return JiyangState.ENTERING_JIYANG
            
        return None
        
    def exit(self, context: StateContext):
        logger.info("准备进入寄养")


class EnteringJiyangState(State):
    """进入寄养界面状态"""
    
    def __init__(self):
        super().__init__(JiyangState.ENTERING_JIYANG)
        self.add_transition(lambda ctx: True, JiyangState.JIYANG_LIST)
        
    def enter(self, context: StateContext):
        logger.info("进入寄养界面")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        time.sleep(2)
        image = screenshot()
        
        # 检查是否进入寄养列表
        if aal.appeear_on(image, queue) or enter_jiejie.appeear_on(image, queue):
            return JiyangState.JIYANG_LIST
            
        return None
        
    def exit(self, context: StateContext):
        logger.info("已进入寄养列表")


class JiyangListState(State):
    """寄养列表状态"""
    
    def __init__(self):
        super().__init__(JiyangState.JIYANG_LIST)
        self.add_transition(has_jiyang_targets, JiyangState.ANALYZING_TARGETS)
        self.add_transition(lambda ctx: ctx.retry_count >= ctx.max_retries, JiyangState.JIYANG_FAILED)
        
    def enter(self, context: StateContext):
        logger.info("在寄养列表界面")
        context.retry_count = 0
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        logger.info("扫描寄养目标")
        
        # 点击全部标签
        if aal.appeear_on_then_click(screenshot(), queue):
            time.sleep(2)
            
        # 分析可用的寄养位置
        context.targets = self._scan_jiyang_targets(context)
        
        if not context.targets and context.retry_count < context.max_retries:
            # 下滑查找更多
            from module.base.method.adb import swipe_down
            swipe_down()
            time.sleep(1)
            context.retry_count += 1
            return None
            
        return None
        
    def exit(self, context: StateContext):
        logger.info(f"找到 {len(context.targets)} 个寄养目标")
        
    def _scan_jiyang_targets(self, context: StateContext) -> list:
        """扫描寄养目标"""
        from module.jiyang.jiyang import find_target
        
        large_img = screenshot()
        
        # 检查是否被挤号 - 使用模板匹配替代OCR
        img = screenshot()
        if hasattr(jihao, 'appeear_on') and jihao.appeear_on(img, queue):
            if hasattr(jihao_1, 'appeear_on') and jihao_1.appeear_on(img, queue):
                logger.info("检测到挤号，使用模板匹配")
                if hasattr(jihao_1, 'appeear_on_then_click') and jihao_1.appeear_on_then_click(img, queue):
                logger.info("检测到被挤号")
                context.error_message = "被挤号"
                return []
        
        # 使用新的寄养逻辑扫描目标
        result = find_target(large_img, context.ji)
        if result == 1:
            # 未找到目标
            return []
        elif result == 2:
            context.error_message = "被挤号"
            return []
            else:
                # 找到了目标
                return context.sorted_ids_rewards
                
        return []


class AnalyzingTargetsState(State):
    """分析寄养目标状态"""
    
    def __init__(self):
        super().__init__(JiyangState.ANALYZING_TARGETS)
        self.add_transition(lambda ctx: ctx.selected_target is not None, JiyangState.SELECTING_TARGET)
        self.add_transition(lambda ctx: not ctx.targets, JiyangState.JIYANG_FAILED)
        
    def enter(self, context: StateContext):
        logger.info("分析寄养目标")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        # 根据新的寄养逻辑选择目标
        context.selected_target = self._select_best_target(context)
        return None
        
    def exit(self, context: StateContext):
        if context.selected_target:
            logger.info(f"选择目标: {context.selected_target}")
        else:
            logger.info("未找到合适的目标")
            
    def _select_best_target(self, context: StateContext):
        """根据模式选择最佳目标"""
        # 使用新的寄养逻辑选择目标
        if context.targets:
            return context.targets[0]  # 暂时返回第一个目标
        return None


class SelectingTargetState(State):
    """选择寄养目标状态"""
    
    def __init__(self):
        super().__init__(JiyangState.SELECTING_TARGET)
        self.add_transition(lambda ctx: True, JiyangState.CONFIRMING_JIYANG)
        
    def enter(self, context: StateContext):
        logger.info("选择寄养目标")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        # 点击选中的目标
        if context.selected_target:
            tap(context.selected_target['x'], context.selected_target['y'])
            time.sleep(2)
            
            # 点击进入结界
            if enter_jiejie.appeear_on_then_click(screenshot(), queue):
                time.sleep(3)
                return JiyangState.CONFIRMING_JIYANG
                
        return None
        
    def exit(self, context: StateContext):
        logger.info("已选择目标")


class ConfirmingJiyangState(State):
    """确认寄养状态"""
    
    def __init__(self):
        super().__init__(JiyangState.CONFIRMING_JIYANG)
        self.add_transition(is_jiyang_completed, JiyangState.JIYANG_SUCCESS)
        self.add_transition(lambda ctx: ctx.retry_count >= ctx.max_retries, JiyangState.JIYANG_FAILED)
        
    def enter(self, context: StateContext):
        logger.info("确认寄养")
        context.retry_count = 0
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        from module.jiyang.jiyang import start
        
        # 如果有选中的目标，执行start函数
        if context.selected_target or context.targets:
            result = start(context.ji)
            if result == 0:
                # 寄养成功
                context.jiyang_confirmed = True
                return JiyangState.JIYANG_SUCCESS
            elif result == 1:
                # 坑位被占用
                logger.info("坑位被占用")
                return JiyangState.JIYANG_FAILED
            elif result == 3000:
                # 卡住了
                return JiyangState.BLOCKED
                
        # 否则继续尝试点击确定
        image = screenshot()
        
        # 点击确定
        if sure.appeear_on_then_click(image, context.queue):
            time.sleep(3)
            
            # 处理候补式神
            image2 = screenshot()
            if sure2.appeear_on_then_click(image2, context.queue):
                logger.info("处理候补式神")
                time.sleep(3)
                
            context.jiyang_confirmed = True
            
        context.retry_count += 1
        return None
        
    def exit(self, context: StateContext):
        logger.info("寄养确认完成")


class JiyangSuccessState(State):
    """寄养成功状态"""
    
    def __init__(self):
        super().__init__(JiyangState.JIYANG_SUCCESS)
        self.add_transition(lambda ctx: True, JiyangState.COMPLETED)
        
    def enter(self, context: StateContext):
        logger.info("寄养成功")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        # 保存截图
        img = screenshot()
        save_screenshot(img, context.ji)
        
        # 获取时间截图
        time_img = screenshot_area((819, 80, 960, 118))
        
        # 关闭游戏
        from module.base.method.adb import close_yys
        close_yys()
        
        # 更新用户信息
        logger.info("更新用户信息")
        time.sleep(1)
        # pull_userdata_id(context.ji.id)  # 不再更新本地数据
        adb_delete_folder()
        time.sleep(1)
        
        # 保存时间截图供返回
        context.time_img = time_img
        
        return JiyangState.COMPLETED
        
    def exit(self, context: StateContext):
        logger.info("寄养流程完成")


class JiyangFailedState(State):
    """寄养失败状态"""
    
    def __init__(self):
        super().__init__(JiyangState.JIYANG_FAILED)
        self.add_transition(lambda ctx: True, JiyangState.COMPLETED)
        
    def enter(self, context: StateContext):
        logger.info("寄养失败")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        # 记录失败原因
        logger.error(f"寄养失败: {context.error_message}")
        return JiyangState.COMPLETED
        
    def exit(self, context: StateContext):
        pass


class ErrorState(State):
    """错误状态"""
    
    def __init__(self):
        super().__init__(JiyangState.ERROR)
        
    def enter(self, context: StateContext):
        logger.error(f"进入错误状态: {context.error_message}")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        # 错误状态是终止状态
        return None
        
    def exit(self, context: StateContext):
        pass


class BlockedState(State):
    """卡住状态"""
    
    def __init__(self):
        super().__init__(JiyangState.BLOCKED)
        self.add_transition(lambda ctx: True, JiyangState.COMPLETED)
        
    def enter(self, context: StateContext):
        logger.warning("检测到卡住")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        # 保存截图
        img = screenshot()
        save_screenshot(img, context.ji)
        
        # 关闭游戏
        from module.base.method.adb import close_yys
        close_yys()
        
        # 删除文件夹
        time.sleep(1)
        adb_delete_folder()
        
        return JiyangState.COMPLETED
        
    def exit(self, context: StateContext):
        pass


class KickedOutState(State):
    """被挤号状态"""
    
    def __init__(self):
        super().__init__(JiyangState.KICKED_OUT)
        self.add_transition(lambda ctx: True, JiyangState.COMPLETED)
        
    def enter(self, context: StateContext):
        logger.warning("检测到被挤号")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        from module.base.method.adb import close_yys
        close_yys()
        
        # 更新用户信息
        time.sleep(1)
        # pull_userdata_id(context.ji.id)  # 不再更新本地数据
        time.sleep(1)
        adb_delete_folder()
        time.sleep(1)
        
        return JiyangState.COMPLETED
        
    def exit(self, context: StateContext):
        pass


class CompletedState(State):
    """完成状态"""
    
    def __init__(self):
        super().__init__(JiyangState.COMPLETED)
        
    def enter(self, context: StateContext):
        logger.info("寄养流程结束")
        
    def execute(self, context: StateContext) -> Optional[JiyangState]:
        # 完成状态是终止状态
        return None
        
    def exit(self, context: StateContext):
        pass