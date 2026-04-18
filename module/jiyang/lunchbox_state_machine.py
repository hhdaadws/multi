"""
午餐盒功能状态机
"""
import time
from enum import Enum
from module.base.logger_manager import logger
from module.base.method.adb import screenshot, tap
from module.base.utils import generate_normal_point
from module.jiyang.asserts import lunch_enter, lunch_get, lunch_jiangli, lunch_cha


class LunchboxState(Enum):
    """午餐盒状态枚举"""
    IDLE = "idle"                    # 空闲状态
    CHECK_CONDITIONS = "check"       # 检查执行条件  
    ENTER_LUNCH = "enter"           # 进入午餐
    GET_LUNCH = "get"               # 获取午餐
    COLLECT_REWARDS = "collect"      # 收集奖励（循环状态）
    CLOSE_LUNCH = "close"           # 关闭午餐界面
    COMPLETE = "complete"           # 完成状态
    ERROR = "error"                 # 错误状态


class LunchboxStateMachine:
    """午餐盒状态机"""
    
    def __init__(self, ji_obj, queue):
        """
        初始化状态机
        
        参数:
            ji_obj: 寄养任务对象，包含lunchbox, fostered_count, foster_count字段
            queue: 队列对象
        """
        self.ji_obj = ji_obj
        self.queue = queue
        self.state = LunchboxState.IDLE
        self.max_retries = 3
        self.current_retry = 0
        self.max_collect_attempts = 10  # 最大奖励收集尝试次数
        self.collect_attempts = 0
        
    def should_execute_lunchbox(self):
        """检查是否应该执行午餐功能"""
        try:
            lunchbox_enabled = getattr(self.ji_obj, 'lunchbox', '否') == '是'
            task_id = getattr(self.ji_obj, 'id', 'N/A')
            
            # 不再检查次数限制，只要开启了饭盒功能就执行
            logger.debug(f"午餐功能检查: task_id={task_id}, lunchbox={lunchbox_enabled}")
            
            # 检查是否已经在本次任务中执行过
            if hasattr(self.ji_obj, '_lunchbox_executed_in_this_run'):
                logger.debug(f"本次任务已执行过午餐功能，跳过")
                return False
            
            return lunchbox_enabled
        except Exception as e:
            logger.error(f"检查午餐功能条件时出错: {e}")
            return False
    
    def execute(self):
        """执行状态机"""
        logger.info("开始执行午餐功能状态机")
        
        # 临时保存队列的回调函数并禁用，避免触发blocked
        original_callback = None
        if self.queue and hasattr(self.queue, 'callback'):
            original_callback = self.queue.callback
            self.queue.callback = None  # 临时禁用回调
            logger.info("临时禁用队列回调，避免误触发blocked状态")
        
        while self.state != LunchboxState.COMPLETE and self.state != LunchboxState.ERROR:
            try:
                if self.state == LunchboxState.IDLE:
                    self._handle_idle()
                elif self.state == LunchboxState.CHECK_CONDITIONS:
                    self._handle_check_conditions()
                elif self.state == LunchboxState.ENTER_LUNCH:
                    self._handle_enter_lunch()
                elif self.state == LunchboxState.GET_LUNCH:
                    self._handle_get_lunch()
                elif self.state == LunchboxState.COLLECT_REWARDS:
                    self._handle_collect_rewards()
                elif self.state == LunchboxState.CLOSE_LUNCH:
                    self._handle_close_lunch()
                    
                time.sleep(0.5)  # 状态间隔延迟，减少延时
                
            except Exception as e:
                logger.error(f"状态机执行出错: {e}")
                self.state = LunchboxState.ERROR
                
        # 恢复队列回调
        if original_callback is not None and self.queue and hasattr(self.queue, 'callback'):
            self.queue.callback = original_callback
            logger.info("恢复队列回调函数")
        
        # 执行完成处理
        if self.state == LunchboxState.COMPLETE:
            self._handle_completion()
            return True
        else:
            logger.warning("午餐功能执行失败")
            return False
    
    def _handle_idle(self):
        """处理空闲状态"""
        logger.debug("状态: IDLE -> CHECK_CONDITIONS")
        self.state = LunchboxState.CHECK_CONDITIONS
    
    def _handle_check_conditions(self):
        """处理条件检查状态"""
        logger.debug("状态: CHECK_CONDITIONS")
        
        if self.should_execute_lunchbox():
            logger.info("午餐功能条件满足，开始执行")
            self.state = LunchboxState.ENTER_LUNCH
        else:
            logger.debug("午餐功能条件不满足，跳过执行")
            self.state = LunchboxState.COMPLETE
    
    def _handle_enter_lunch(self):
        """处理进入午餐状态"""
        logger.debug("状态: ENTER_LUNCH")
        
        image = screenshot()
        if image is None:
            self._handle_retry("截图失败")
            return
        
        # 先检查是否在寄养界面 - 使用tag按钮作为判断标准
        from module.jiyang.asserts import tag, jiyang, enter_jiejie
        if not tag.appeear_on(image, self.queue):
            logger.warning("未检测到tag按钮，可能不在寄养界面")
            # 也检查jiyang图标作为备用判断
            if not jiyang.appeear_on(image, self.queue):
                logger.warning("jiyang图标也未检测到，确认不在寄养界面")
                # 尝试点击寄养入口
                if enter_jiejie.appeear_on_then_click(image, self.queue):
                    logger.info("点击寄养入口，等待界面加载")
                    time.sleep(1.5)  # 减少等待时间
                    image = screenshot()  # 重新截图
                    # 再次检查是否进入寄养界面
                    if not tag.appeear_on(image, self.queue):
                        self._handle_retry("点击入口后仍未进入寄养界面")
                        return
                else:
                    self._handle_retry("不在寄养界面，无法执行午餐功能")
                    return
            else:
                logger.info("虽然没有tag但检测到jiyang图标，继续尝试")
            
        if lunch_enter.appeear_on_then_click(image, self.queue):
            logger.info("成功点击进入午餐")
            self.state = LunchboxState.GET_LUNCH
            self.current_retry = 0  # 重置重试次数
            time.sleep(1.2)  # 等待界面加载，减少延时
        else:
            logger.warning("未找到午餐入口按钮，可能需要检查图片模板或界面状态")
            self._handle_retry("未找到进入午餐按钮")
    
    def _handle_get_lunch(self):
        """处理获取午餐状态"""
        logger.debug("状态: GET_LUNCH")
        
        image = screenshot()
        if image is None:
            self._handle_retry("截图失败")
            return
            
        if lunch_get.appeear_on_then_click(image, self.queue):
            logger.info("成功点击获取午餐")
            self.state = LunchboxState.COLLECT_REWARDS
            self.current_retry = 0
            self.collect_attempts = 0  # 重置收集尝试次数
            time.sleep(1.2)  # 减少延时
        else:
            self._handle_retry("未找到获取午餐按钮")
    
    def _handle_collect_rewards(self):
        """处理收集奖励状态"""
        logger.debug("状态: COLLECT_REWARDS")
        
        if self.collect_attempts >= self.max_collect_attempts:
            logger.warning(f"奖励收集尝试次数达到上限({self.max_collect_attempts})，切换到关闭状态")
            self.state = LunchboxState.CLOSE_LUNCH
            return
        
        image = screenshot()
        if image is None:
            self._handle_retry("截图失败")
            return
            
        if lunch_jiangli.appeear_on(image, self.queue):
            # 找到奖励按钮，点击指定区域
            logger.info(f"找到奖励按钮，点击区域(570,10,580,20) - 第{self.collect_attempts + 1}次")
            points = generate_normal_point(570, 10, 580, 20)
            tap(points[0], points[1])
            self.collect_attempts += 1
            time.sleep(0.8)  # 等待奖励领取动画，减少延时
        else:
            # 没有找到奖励按钮，说明奖励收集完毕
            logger.info("未找到奖励按钮，奖励收集完毕")
            self.state = LunchboxState.CLOSE_LUNCH
            self.current_retry = 0
    
    def _handle_close_lunch(self):
        """处理关闭午餐状态"""
        logger.debug("状态: CLOSE_LUNCH")
        
        image = screenshot()
        if image is None:
            self._handle_retry("截图失败")
            return
            
        if lunch_cha.appeear_on_then_click(image, self.queue):
            logger.info("成功点击关闭午餐")
            self.state = LunchboxState.COMPLETE
            time.sleep(1.2)  # 等待界面关闭，减少延时
        else:
            self._handle_retry("未找到关闭午餐按钮")
    
    def _handle_completion(self):
        """处理完成状态"""
        logger.info("午餐功能执行完成")
        try:
            # 设置标记，防止本次任务重复执行
            self.ji_obj._lunchbox_executed_in_this_run = True
            logger.info("已设置午餐功能执行标记，本次任务不会重复执行")
            
            # 不再清零寄养次数，因为没有次数限制了
            # self.ji_obj.fostered_count = 0
            
            # 清空队列，避免重复元素
            if self.queue and hasattr(self.queue, 'queue'):
                self.queue.queue.clear()
                logger.info("清空队列，避免重复元素触发blocked")
                
        except Exception as e:
            logger.error(f"清零寄养次数时出错: {e}")
    
    def _handle_retry(self, reason):
        """处理重试逻辑"""
        self.current_retry += 1
        logger.warning(f"午餐功能执行失败: {reason} (重试 {self.current_retry}/{self.max_retries})")
        
        if self.current_retry >= self.max_retries:
            logger.error("午餐功能重试次数达到上限，切换到错误状态")
            self.state = LunchboxState.ERROR
        else:
            # 短暂等待后重试当前状态
            time.sleep(1.5)  # 减少重试等待时间
    
    def reset(self):
        """重置状态机"""
        self.state = LunchboxState.IDLE
        self.current_retry = 0
        self.collect_attempts = 0
        logger.debug("状态机已重置")


def execute_lunchbox_if_needed(ji_obj, queue):
    """
    如果满足条件则执行午餐功能
    
    参数:
        ji_obj: 寄养任务对象
        queue: 队列对象
        
    返回:
        bool/None: True表示成功执行，False表示尝试执行但失败，None表示条件不满足未执行
    """
    state_machine = LunchboxStateMachine(ji_obj, queue)
    
    # 先检查条件
    if not state_machine.should_execute_lunchbox():
        return None  # 条件不满足，未执行
    
    # 执行状态机
    return state_machine.execute()  # True=成功，False=失败