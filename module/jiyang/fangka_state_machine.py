#!/usr/bin/env python3
"""
放卡任务状态机 - 实现可回退状态的状态机机制
"""

from enum import Enum
from typing import Dict, List, Optional, Callable, Any
import time
import cv2
import numpy as np
from module.base.logger_manager import logger
from module.jiyang.asserts import *
from module.base.method.adb import screenshot, tap, swipe_down
from module.base.utils import generate_normal_point
from module.base.global_cache_manager import get_global_cache_manager
from module.base.screenshot_saver import save_task_progress_screenshot
from module.base.error_codes import ErrorCode
from collections import deque

from module.ocr.ocr import v4timeocr, v4timeocrfangka
from module.base.image_recognition import check_and_handle_images, image_recognition_manager

# 全局缓存管理器实例
cache_manager = get_global_cache_manager()

# 定义CustomQueue类（复制自jiyang.py）
class CustomQueue:
    def __init__(self, capacity=20, callback=None):
        self.capacity = capacity
        self.queue = deque(maxlen=capacity)
        self.callback = callback

    def add(self, item):
        if len(self.queue) >= self.capacity:
            self.queue.popleft()
        self.queue.append(item)
        if len(self.queue) == self.capacity and len(set(self.queue)) == 1:
            if self.callback:
                self.callback()

    def __str__(self):
        return f"Queue: {list(self.queue)}"

# 创建全局queue实例
def close_yys_pull_info():
    pass  # 简化的回调函数

# 放卡任务使用80的容量，确保更稳定的退出检测
queue = CustomQueue(capacity=80, callback=close_yys_pull_info)

# 使用time.sleep而不是从adb导入
def sleep(seconds):
    time.sleep(seconds)

# ================================
# 使用全局缓存系统
# ================================

# 移除了旧的缓存系统，现在使用全局缓存管理器
from module.base.global_cache_manager import get_global_cache_manager, get_cached_screenshot

# 便捷函数，兼容旧代码
def cached_screenshot(force_new=False):
    """兼容旧代码的缓存截图函数"""
    try:
        from module.base.method.adb import get_current_adb_device
        device_id = get_current_adb_device()
        return get_cached_screenshot(device_id, force_new)
    except:
        return get_cached_screenshot("default", force_new)

# 全局变量：存储激活的小时数，供外层GUI获取
last_fangka_activated_hours = None

def parse_ocr_time(ocr_result: str) -> Optional[int]:
    """
    解析OCR识别的时间字符串
    
    Args:
        ocr_result: OCR识别结果，格式如 "05:30:45" 或 "5小时"
    
    Returns:
        剩余小时数，如果是00:00:00返回0，解析失败返回None
    """
    import re
    
    if not ocr_result:
        return None
    
    # 清理OCR结果，处理常见识别错误
    ocr_result = ocr_result.replace('O', '0').replace('o', '0')
    ocr_result = ocr_result.replace('：', ':')  # 中文冒号转英文
    
    # 尝试匹配 hh:mm:ss 格式
    time_pattern = r'(\d{1,2}):(\d{2}):(\d{2})'
    match = re.search(time_pattern, ocr_result)
    
    if match:
        hours = int(match.group(1))
        minutes = int(match.group(2))
        seconds = int(match.group(3))
        
        # 如果是 00:00:00，表示需要放卡
        if hours == 0 and minutes == 0 and seconds == 0:
            logger.info(f"⏰ 识别到00:00:00，需要放新卡")
            return 0
        
        # 转换为小时数（向上取整）
        total_hours = hours
        if minutes > 0 or seconds > 0:
            total_hours += 1  # 有余数就加1小时
        
        logger.info(f"🕐 识别到剩余时间 {hours:02d}:{minutes:02d}:{seconds:02d}，向上取整为 {total_hours} 小时")
        return total_hours
    
    # 兼容旧格式 "XX小时"
    hour_pattern = r'(\d+)\s*小时'
    match = re.search(hour_pattern, ocr_result)
    if match:
        hours = int(match.group(1))
        logger.info(f"🕐 识别到剩余时间 {hours} 小时")
        return hours
    
    logger.warning(f"⚠️ 无法解析时间格式: {ocr_result}")
    return None

def smart_wait_for_ui_change(max_wait=2.0, check_interval=0.1):
    """智能等待UI变化，替代固定sleep"""
    start_time = time.time()
    
    # 获取当前设备ID
    try:
        from module.base.method.adb import get_current_adb_device
        device_id = get_current_adb_device()
    except:
        device_id = "default"
    
    prev_screenshot = get_cached_screenshot(device_id, force_new=False)
    
    while time.time() - start_time < max_wait:
        sleep(check_interval)
        current_screenshot = get_cached_screenshot(device_id, force_new=True)  # 强制获取新截图
        
        # 简单的图像差异检测
        if prev_screenshot is not None and current_screenshot is not None:
            # 计算图像差异（简化版本）
            if not np.array_equal(prev_screenshot, current_screenshot):
                logger.info(f"检测到UI变化，等待时间: {time.time() - start_time:.2f}s")
                return True
        
        prev_screenshot = current_screenshot
    
    logger.info(f"智能等待超时: {max_wait}s")
    return False

def detect_multiple_buttons(image, button_dict, threshold=0.8):
    """
    并行检测多个按钮，使用简单模板匹配
    
    Args:
        image: 目标图像
        button_dict: {name: button} 按钮字典
        threshold: 匹配阈值
    
    Returns:
        dict: {name: (found, click_point)} 检测结果
    """
    results = {}
    
    for name, button in button_dict.items():
        if not hasattr(button, 'image') or button.image is None:
            results[name] = (False, None)
            continue
            
        found, max_val, best_loc = simple_template_match(
            image, button.image, threshold=threshold
        )
        
        if found:
            # 计算点击坐标
            template_h, template_w = button.image.shape[:2]
            center_x = best_loc[0] + template_w // 2
            center_y = best_loc[1] + template_h // 2
            results[name] = (True, (center_x, center_y))
        else:
            results[name] = (False, None)
    
    return results

def simple_template_match(image, template, threshold=0.8):
    """
    简单模板匹配 - 只使用原始1.0x缩放
    
    Args:
        image: 目标图像
        template: 模板图像  
        threshold: 匹配阈值
    
    Returns:
        tuple: (found, max_val, best_loc) 或 (False, 0, None)
    """
    if image is None or template is None:
        return False, 0, None
    
    # 转换为灰度图
    if len(image.shape) == 3:
        image_gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else:
        image_gray = image
        
    if len(template.shape) == 3:
        template_gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    else:
        template_gray = template
    
    # 检查模板是否超出图像边界
    if template_gray.shape[1] > image_gray.shape[1] or template_gray.shape[0] > image_gray.shape[0]:
        return False, 0, None
    
    # 模板匹配
    result = cv2.matchTemplate(image_gray, template_gray, cv2.TM_CCOEFF_NORMED)
    min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
    
    # 判断是否找到匹配
    if max_val >= threshold:
        return True, max_val, max_loc
    else:
        return False, max_val, None

def enhanced_button_detection(image, button, threshold=0.8, use_cache=True):
    """
    增强的按钮检测，使用简单模板匹配和缓存 - 优化版本
    
    Args:
        image: 目标图像
        button: 按钮对象
        threshold: 匹配阈值（默认0.8）
        use_cache: 是否使用缓存
    
    Returns:
        tuple: (found, click_point) 或 (False, None)
    """
    if not hasattr(button, 'image') or button.image is None:
        return False, None
    
    # 生成唯一的按钮标识符，避免缓存冲突
    if hasattr(button, 'name') and button.name:
        button_name = button.name
    else:
        # 使用图像的哈希值作为唯一标识符
        import hashlib
        import numpy as np
        image_hash = hashlib.md5(np.array(button.image).tobytes()).hexdigest()[:8]
        button_name = f"button_{image_hash}"
    
    # 尝试从缓存获取结果
    if use_cache:
        # 如果是使用哈希生成的button_name，验证缓存是否对应同一个按钮图像
        if button_name.startswith("button_"):
            cached_result = cache_manager.get_template_match_result(
                template_name=button_name,
                template_image=button.image,
                screen_image=image,
                threshold=threshold
            )
        else:
            cached_result = cache_manager.get_template_match_result(
                template_name=button_name,
                template_image=button.image,
                screen_image=image,
                threshold=threshold
            )
        
        if cached_result is not None:
            found, click_point, confidence = cached_result
            logger.debug(f"缓存命中: {button_name} (置信度: {confidence:.3f})")
            return found, click_point
    
    # 缓存未命中，执行实际匹配
    found, max_val, best_loc = simple_template_match(
        image, button.image, threshold
    )
    
    if found:
        # 计算点击坐标（模板中心点）
        template_h, template_w = button.image.shape[:2]
        center_x = best_loc[0] + template_w // 2
        center_y = best_loc[1] + template_h // 2
        click_point = (center_x, center_y)
        
        logger.info(f"模板匹配成功: {button_name}, 匹配度={max_val:.3f}, 位置={click_point}")
        
        # 存储到缓存
        if use_cache:
            cache_manager.store_template_match_result(
                template_name=button_name,
                screen_image=image,
                result=(True, click_point, max_val)
            )
        
        return True, click_point
    else:
        # 未找到也缓存结果（避免重复计算）
        if use_cache and max_val > 0.5:  # 只缓存有一定匹配度的失败结果
            cache_manager.store_template_match_result(
                template_name=button_name,
                screen_image=image,
                result=(False, None, max_val)
            )
        
        return False, None

def cached_screenshot():
    """获取缓存截图的便捷函数"""
    return cache_manager.get_screenshot()

def clear_cache_on_state_change(new_state):
    """状态变化时清理缓存"""
    # 清理缓存以避免状态干扰
    cache_manager.clear_cache("l1")
    logger.debug(f"状态切换到 {new_state}，已清理相关缓存")


class FangkaState(Enum):
    """放卡任务状态枚举"""
    INIT = "初始化"
    WAIT_JIACHENG = "等待加成界面"
    JIYANG_LOOP = "寄养循环"
    HANDLE_POPUP = "处理弹窗"
    FIND_LIAO = "寻找liao按钮"
    FIND_JIEJIE = "寻找jiejie按钮" 
    FIND_TAG = "寻找tag按钮"
    CLICK_JIEJIEKA = "点击结界卡按钮"
    WAIT_QUANBU = "等待全部按钮"
    HANDLE_XIEXIA = "处理卸下按钮"
    HANDLE_QUEREN = "处理确认按钮"
    SET_ORDER = "设置排序"
    SELECT_TYPE = "选择类型"
    SELECT_CARD = "选择卡片"
    OCR_AND_ACTIVATE = "OCR识别并激活"
    CONFIRM_ACTIVATION = "确认激活"
    UPDATE_TIME = "更新时间"
    CLOSE_GAME = "关闭游戏"
    SUCCESS = "成功"
    FAILED = "失败"


class FangkaStateMachine:
    """放卡任务状态机类 - 支持状态回退"""
    
    def __init__(self, ji):
        self.ji = ji
        self.current_state = FangkaState.INIT
        self.state_history: List[FangkaState] = []  # 状态历史，用于回退
        self.state_data: Dict[str, Any] = {}  # 状态数据存储
        self.max_attempts_per_state = 10  # 每个状态的最大尝试次数
        self.blocked = False
        self.error_code = None  # 错误码，如4表示退寮
        self.error_msg = None  # 错误消息
        self.last_recognition_check = 0  # 图片识别检查时间
        
        # 清理可能存在的错误缓存（unknown_button）
        try:
            cache_manager.clear_cache("all")
            logger.info("🧹 已清理缓存，避免按钮识别错误")
        except Exception as e:
            logger.warning(f"⚠️ 清理缓存失败: {e}")
        
        # 状态处理函数映射
        self.state_handlers: Dict[FangkaState, Callable] = {
            FangkaState.INIT: self._handle_init,
            FangkaState.WAIT_JIACHENG: self._handle_wait_jiacheng,
            FangkaState.JIYANG_LOOP: self._handle_jiyang_loop,
            FangkaState.HANDLE_POPUP: self._handle_popup,
            FangkaState.FIND_LIAO: self._handle_find_liao,
            FangkaState.FIND_JIEJIE: self._handle_find_jiejie,
            FangkaState.FIND_TAG: self._handle_find_tag,
            FangkaState.CLICK_JIEJIEKA: self._handle_click_jiejieka,
            FangkaState.WAIT_QUANBU: self._handle_wait_quanbu,
            FangkaState.HANDLE_XIEXIA: self._handle_xiexia,
            FangkaState.HANDLE_QUEREN: self._handle_queren,
            FangkaState.SET_ORDER: self._handle_set_order,
            FangkaState.SELECT_TYPE: self._handle_select_type,
            FangkaState.SELECT_CARD: self._handle_select_card,
            FangkaState.OCR_AND_ACTIVATE: self._handle_ocr_and_activate,
            FangkaState.CONFIRM_ACTIVATION: self._handle_confirm_activation,
            FangkaState.UPDATE_TIME: self._handle_update_time,
            FangkaState.CLOSE_GAME: self._handle_close_game,
            FangkaState.SUCCESS: self._handle_success,
            FangkaState.FAILED: self._handle_failed
        }
        
        # 状态转换规则
        self.state_transitions: Dict[FangkaState, List[FangkaState]] = {
            FangkaState.INIT: [FangkaState.WAIT_JIACHENG],
            FangkaState.WAIT_JIACHENG: [FangkaState.JIYANG_LOOP],
            FangkaState.JIYANG_LOOP: [FangkaState.HANDLE_POPUP, FangkaState.FIND_LIAO, FangkaState.FIND_TAG, FangkaState.FAILED],
            FangkaState.HANDLE_POPUP: [FangkaState.JIYANG_LOOP],
            FangkaState.FIND_LIAO: [FangkaState.FIND_JIEJIE],
            FangkaState.FIND_JIEJIE: [FangkaState.FIND_TAG, FangkaState.JIYANG_LOOP],  # 可回退到寄养循环
            FangkaState.FIND_TAG: [FangkaState.WAIT_QUANBU, FangkaState.JIYANG_LOOP],  # 直接跳转到等待quanbu，可回退到寄养循环
            FangkaState.CLICK_JIEJIEKA: [FangkaState.WAIT_QUANBU, FangkaState.FIND_TAG],  # 可回退到寻找tag
            FangkaState.WAIT_QUANBU: [FangkaState.HANDLE_XIEXIA, FangkaState.FIND_TAG],  # 进入处理卸下，可回退到寻找tag
            FangkaState.HANDLE_XIEXIA: [FangkaState.HANDLE_QUEREN, FangkaState.SET_ORDER, FangkaState.WAIT_QUANBU, FangkaState.UPDATE_TIME],  # 进入处理确认或直接设置排序，可回退到等待quanbu，或直接更新时间（放卡时间OCR调试）
            FangkaState.HANDLE_QUEREN: [FangkaState.SET_ORDER, FangkaState.HANDLE_XIEXIA],  # 进入设置排序，可回退到处理卸下
            FangkaState.SET_ORDER: [FangkaState.SELECT_TYPE, FangkaState.HANDLE_QUEREN, FangkaState.HANDLE_XIEXIA],  # 进入选择类型，可回退到处理确认或处理卸下
            FangkaState.SELECT_TYPE: [FangkaState.SELECT_CARD, FangkaState.SET_ORDER],  # 进入选择卡片，可回退到设置排序
            FangkaState.SELECT_CARD: [FangkaState.OCR_AND_ACTIVATE, FangkaState.SELECT_TYPE, FangkaState.UPDATE_TIME],  # 进入OCR激活，可回退到选择类型，或直接更新时间（无卡片/超限情况）
            FangkaState.OCR_AND_ACTIVATE: [FangkaState.CONFIRM_ACTIVATION, FangkaState.SELECT_CARD],  # 进入确认激活，可回退到选择卡片
            FangkaState.CONFIRM_ACTIVATION: [FangkaState.UPDATE_TIME, FangkaState.OCR_AND_ACTIVATE],  # 进入更新时间，可回退到OCR激活
            FangkaState.UPDATE_TIME: [FangkaState.CLOSE_GAME],  # 进入关闭游戏
            FangkaState.CLOSE_GAME: [FangkaState.SUCCESS, FangkaState.FAILED],  # 进入成功状态或失败状态
            FangkaState.SUCCESS: [],
            FangkaState.FAILED: []
        }
    
    def transition_to(self, new_state: FangkaState, save_history: bool = True) -> bool:
        """状态转换"""
        if new_state not in self.state_transitions[self.current_state]:
            logger.warning(f"非法状态转换: {self.current_state.value} -> {new_state.value}")
            return False
        
        if save_history:
            self.state_history.append(self.current_state)
        
        logger.info(f"状态转换: {self.current_state.value} -> {new_state.value}")
        
        # 状态切换时清理相关缓存
        clear_cache_on_state_change(new_state.value)
        
        self.current_state = new_state
        return True
    
    def rollback_state(self) -> bool:
        """回退到上一个状态"""
        if not self.state_history:
            logger.warning("无法回退：没有历史状态")
            return False
        
        prev_state = self.state_history.pop()
        logger.info(f"状态回退: {self.current_state.value} -> {prev_state.value}")
        self.current_state = prev_state
        return True
    
    def run(self) -> int:
        """运行状态机
        
        Returns:
            int: 0表示成功，其他值表示具体错误码（如4表示退寮）
        """
        logger.info("🚀 启动放卡任务状态机")
        
        # 清理所有缓存，确保新任务的干净状态
        cache_manager.clear_cache("all")
        
        max_iterations = 50  # 防止无限循环
        iterations = 0
        start_time = time.time()
        
        while iterations < max_iterations:
            # 放卡任务不应该因为blocked状态失败
            # blocked通常是Queue检测到界面卡死，但放卡任务有自己的超时机制
            if self.blocked:
                logger.warning("检测到blocked状态，但放卡任务继续执行")
                # 清空queue，重置blocked状态
                queue.queue.clear()
                self.blocked = False
            
            current_handler = self.state_handlers.get(self.current_state)
            if not current_handler:
                logger.error(f"未找到状态处理函数: {self.current_state.value}")
                self.transition_to(FangkaState.FAILED)
                break
            
            logger.info(f"执行状态: {self.current_state.value}")
            
            # 定期清理过期缓存条目
            if iterations % 10 == 0:
                cache_manager.cleanup_expired()
            
            try:
                # 执行当前状态的处理函数
                result = current_handler()
                
                if self.current_state == FangkaState.SUCCESS:
                    end_time = time.time()
                    execution_time = end_time - start_time
                    
                    # 输出缓存统计信息
                    cache_stats = cache_manager.get_cache_stats()
                    logger.info("🎉 放卡任务状态机执行成功")
                    logger.info(f"⏱️ 总执行时间: {execution_time:.2f}秒")
                    logger.info(f"📊 缓存统计: {cache_stats}")
                    
                    return 0  # 成功返回0
                elif self.current_state == FangkaState.FAILED:
                    end_time = time.time()
                    execution_time = end_time - start_time
                    cache_stats = cache_manager.get_cache_stats()
                    
                    logger.error(f"❌ 放卡任务状态机执行失败，错误码: {self.error_code}")
                    logger.info(f"⏱️ 执行时间: {execution_time:.2f}秒")
                    logger.info(f"📊 缓存统计: {cache_stats}")
                    
                    # 返回具体的错误码，如果没有设置则返回3000
                    return self.error_code if self.error_code else 3000
                    
            except Exception as e:
                logger.error(f"状态处理异常: {self.current_state.value}, 错误: {e}")
                import traceback
                traceback.print_exc()
                self.transition_to(FangkaState.FAILED)
                break
            
            iterations += 1
        
        end_time = time.time()
        execution_time = end_time - start_time
        cache_stats = cache_manager.get_cache_stats()
        
        logger.error("状态机执行超时或异常终止")
        logger.info(f"⏱️ 执行时间: {execution_time:.2f}秒")
        logger.info(f"📊 缓存统计: {cache_stats}")
        
        # 返回错误码，如果有设置则返回具体错误码，否则返回3000
        return self.error_code if self.error_code else 3000
    
    def _handle_init(self):
        """处理初始化状态"""
        logger.info("初始化放卡任务状态机")
        self.state_data['attempts'] = 0
        self.state_data['times'] = 0
        self.transition_to(FangkaState.WAIT_JIACHENG)
    
    def _handle_wait_jiacheng(self):
        """等待加成界面"""
        # 这个状态已经在_start_game_for_fangka中处理过了
        # 直接转换到寄养循环
        self.transition_to(FangkaState.JIYANG_LOOP)
    
    def _handle_jiyang_loop(self):
        """处理寄养循环"""
        if self.state_data.get('times', 0) > 15:  # 增加到15次，给更多时间处理
            logger.warning("寄养循环超时（15次），可能界面异常")
            self.transition_to(FangkaState.FAILED)
            return
        
        large_image = cached_screenshot()
        if large_image is None:
            sleep(1)
            return
        
        # 定期检查自定义图片识别任务（使用已有的截图）
        import time
        current_time = time.time()
        check_interval = image_recognition_manager.get_check_interval()
        if current_time - self.last_recognition_check >= check_interval:
            try:
                # 传入当前截图，避免重复截图
                executed_tasks = check_and_handle_images(large_image)
                if executed_tasks:
                    logger.info(f"[状态机] 执行了自定义图片识别任务: {executed_tasks}")
            except Exception as e:
                logger.info(f"[状态机] 自定义图片识别检查失败: {e}")
            self.last_recognition_check = current_time
        
        # 检查退寮按钮
        if tuiliao.appeear_on(large_image, queue):
            logger.info("放卡任务中检测到退寮按钮")
            # 保存失败截图 - 已删除
            # from module.jiyang.jiyang import save_failure_screenshot_before_close
            # save_failure_screenshot_before_close(self.ji.id, 4, self.ji.name)
            self.error_code = 4
            self.error_msg = "检测到退寮"
            self.transition_to(FangkaState.FAILED)
            return
        
        # 检查xsjujue拒绝弹窗 - 优先处理
        if xsjujue.appeear_on(large_image, queue):
            logger.info("放卡循环中检测到xsjujue弹窗，点击拒绝")
            if xsjujue.appeear_on_then_click(large_image, queue):
                sleep(1.0)
                logger.info("已点击xsjujue拒绝按钮")
            return
        
        # 检查弹窗
        if (cha.appeear_on(large_image, queue) or
            cha3.appeear_on(large_image, queue) or
            accept1.appeear_on(large_image, queue) or
            accept.appeear_on(large_image, queue) or
            quxiao.appeear_on(large_image, queue) or
            bind.appeear_on(large_image, queue) or
            close.appeear_on(large_image, queue) or
            jihao.appeear_on(large_image, queue) or
            jixu.appeear_on(large_image, queue) or
            jiachengif.appeear_on(large_image, queue) or
            dkjiacheng.appeear_on(large_image, queue)):
            self.transition_to(FangkaState.HANDLE_POPUP)
            return
        
        # 检查liao按钮（与寄养任务保持一致）
        if (liao20.appeear_on(large_image, queue) or
            liao16.appeear_on(large_image, queue) or
            liao15.appeear_on(large_image, queue) or
            liao12.appeear_on(large_image, queue) or
            liao11.appeear_on(large_image, queue) or
            liao10.appeear_on(large_image, queue) or
            liao.appeear_on(large_image, queue) or
            liao1.appeear_on(large_image, queue) or
            liao2.appeear_on(large_image, queue) or
            tag6.appeear_on(large_image, queue) or
            liao3.appeear_on(large_image, queue)):
            self.transition_to(FangkaState.FIND_LIAO)
            return
        
        # 检查tag按钮
        if tag.appeear_on(large_image, queue):
            logger.info("在寄养循环中直接找到tag按钮")
            self.transition_to(FangkaState.CLICK_JIEJIEKA)
            return
        
        # 检查jiejie按钮
        if jiejie.appeear_on(large_image, queue):
            jiejie.appeear_on_then_click(large_image, queue)
            sleep(1)
            return
        
        # 智能处理close_gg广告弹窗
        # 只有当close_gg单独出现（jiejie和tag都不在画面中）时才点击
        if close_gg.appeear_on(large_image, queue):
            # 重新检查jiejie和tag是否同时存在（使用同一张截图避免状态变化）
            if not jiejie.appeear_on(large_image, queue) and not tag.appeear_on(large_image, queue):
                logger.info("检测到close_gg广告弹窗（jiejie和tag都不存在），点击关闭")
                if close_gg.appeear_on_then_click(large_image, queue):
                    logger.info("已关闭广告弹窗")
                    sleep(0.5)  # 短暂等待界面刷新
                    return
            else:
                logger.info("close_gg与jiejie/tag同时存在，跳过close_gg点击以避免误操作")
        
        # 检查jiyang按钮
        if jiyang.appeear_on(large_image, queue) and not enter_jiejie.appeear_on(large_image, queue):
            # 使用设备感知的随机坐标替代硬编码坐标
            from module.base.utils import generate_device_aware_point
            exit_points = generate_device_aware_point(855, 35, 865, 45)
            tap(exit_points[0], exit_points[1])
            sleep(2)
            return
        
        # 继续循环
        points = generate_normal_point(940, 520, 960, 540)
        tap(points[0], points[1])
        sleep(3)
        self.state_data['times'] = self.state_data.get('times', 0) + 1
    
    def _handle_popup(self):
        """处理弹窗（添加延迟和双重验证）"""
        large_image = screenshot()
        if large_image is None:
            self.transition_to(FangkaState.JIYANG_LOOP)
            return
        
        # 优先检查xsjujue拒绝弹窗
        if xsjujue.appeear_on(large_image, queue):
            logger.info("弹窗处理中检测到xsjujue，点击拒绝")
            if xsjujue.appeear_on_then_click(large_image, queue):
                sleep(1.0)
                logger.info("已点击xsjujue拒绝按钮")
            self.transition_to(FangkaState.JIYANG_LOOP)
            return
        
        # 检查新的加成弹窗（添加延迟和双重验证）
        if dkjiacheng.appeear_on(large_image, queue):
            logger.info("状态机检测到dkjiacheng弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            large_image = screenshot()
            if large_image is None:
                logger.warning("重新截图失败，跳过dkjiacheng处理")
            elif not dkjiacheng.appeear_on(large_image, queue):
                logger.info("dkjiacheng弹窗已消失，无需处理")
            else:
                # dkjiacheng仍然存在，寻找并点击dkjiachengjj按钮
                if dkjiachengjj.appeear_on_then_click(large_image, queue):
                    logger.info("点击dkjiachengjj按钮")
                    sleep(1.0)  # 点击后等待1秒
        
        # 处理其他弹窗（添加延迟和双重验证）
        elif cha3.appeear_on(large_image, queue):
            logger.info("检测到cha3弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            large_image = screenshot()
            if large_image is not None and cha3.appeear_on(large_image, queue):
                logger.info("cha3弹窗确认存在，点击关闭")
                cha3.appeear_on_then_click(large_image, queue)
                sleep(1.0)

        elif cha.appeear_on(large_image, queue):
            logger.info("检测到cha弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            large_image = screenshot()
            if large_image is None:
                logger.warning("重新截图失败，跳过cha处理")
            elif not cha.appeear_on(large_image, queue):
                logger.info("cha弹窗已消失，无需处理")
            else:
                logger.info("cha弹窗确认存在，点击关闭")
                if cha.appeear_on_then_click(large_image, queue):
                    sleep(1.0)
                    logger.info("已关闭cha弹窗")

        elif accept1.appeear_on(large_image, queue):
            logger.info("检测到accept1弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            large_image = screenshot()
            if large_image is not None and accept1.appeear_on(large_image, queue):
                logger.info("accept1弹窗确认存在，点击")
                accept1.appeear_on_then_click(large_image, queue)
                sleep(1.0)
        
        elif accept.appeear_on(large_image, queue):
            logger.info("检测到accept弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            large_image = screenshot()
            if large_image is not None and accept.appeear_on(large_image, queue):
                logger.info("accept弹窗确认存在，点击")
                accept.appeear_on_then_click(large_image, queue)
                sleep(1.0)
        
        # 检查quxiao弹窗
        elif quxiao.appeear_on(large_image, queue):
            logger.info("检测到quxiao弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            large_image = screenshot()
            if large_image is None:
                logger.warning("重新截图失败，跳过quxiao处理")
            elif not quxiao.appeear_on(large_image, queue):
                logger.info("quxiao弹窗已消失，无需处理")
            else:
                # 如果quxiao仍然存在，检查是否有quxiao_1按钮
                if quxiao_1.appeear_on(large_image, queue):
                    logger.info("检测到quxiao_1按钮，点击quxiao_1")
                    if quxiao_1.appeear_on_then_click(large_image, queue):
                        sleep(1.0)  # 点击后等待1秒
                        
                        # 再次截图确认弹窗状态
                        large_image = screenshot()
                        if large_image is not None and quxiao.appeear_on(large_image, queue):
                            logger.info("quxiao弹窗仍存在，执行固定坐标点击")
                            points = generate_normal_point(310, 332, 420, 389)
                            tap(points[0], points[1])
                        else:
                            logger.info("quxiao弹窗已关闭")
                else:
                    # 如果只有quxiao没有quxiao_1，等待后点击固定坐标
                    logger.info("未找到quxiao_1按钮，点击固定坐标")
                    points = generate_normal_point(310, 332, 420, 389)
                    tap(points[0], points[1])
                    sleep(1.0)  # 点击后等待1秒
        
        # 检查bind弹窗
        elif bind.appeear_on(large_image, queue):
            logger.info("检测到绑定手机按钮，跳过")
            if bind.appeear_on_then_click(large_image, queue):
                sleep(1.0)
        
        # 检查close弹窗
        elif close.appeear_on(large_image, queue):
            logger.info("检测到个性化推荐弹窗，关闭")
            if close.appeear_on_then_click(large_image, queue):
                sleep(1.0)
        
        # 检查jihao弹窗
        elif jihao.appeear_on(large_image, queue):
            logger.info("检测到jihao弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            large_image = screenshot()
            if large_image is not None and jihao.appeear_on(large_image, queue):
                logger.info("jihao弹窗确认存在，寻找jihao_1按钮")
                if jihao_1.appeear_on(large_image, queue):
                    logger.info("状态机中找到jihao_1按钮，点击")
                    if jihao_1.appeear_on_then_click(large_image, queue):
                        pass
            logger.info("状态机中被挤号")
            from module.jiyang.jiyang import save_failure_screenshot_before_close
            save_failure_screenshot_before_close(self.ji.id, 2, self.ji.name)
            self.error_code = 2
            self.error_msg = "账号被挤下线"
            self.transition_to(FangkaState.FAILED)
            return
        
        # 检查jixu弹窗（继续战斗）
        elif jixu.appeear_on(large_image, queue):
            logger.info("检测到jixu继续战斗弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            large_image = screenshot()
            if large_image is None:
                logger.warning("重新截图失败，跳过jixu处理")
            elif not jixu.appeear_on(large_image, queue):
                logger.info("jixu弹窗已消失，无需处理")
            else:
                # jixu仍然存在，寻找并点击jixu_1按钮
                if jixu_1.appeear_on(large_image, queue):
                    logger.info("找到jixu_1按钮，点击退出战斗")
                    if jixu_1.appeear_on_then_click(large_image, queue):
                        sleep(1.0)  # 点击后等待1秒
                        logger.info("已点击退出继续战斗弹框")
                else:
                    logger.info("未找到jixu_1按钮，点击固定坐标")
                    points = generate_normal_point(355, 294, 455, 334)
                    tap(points[0], points[1])
                    sleep(1.0)  # 点击后等待1秒
        
        # 检查jiachengif弹窗（加成弹窗）
        elif jiachengif.appeear_on(large_image, queue):
            logger.info("检测到jiachengif加成弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            large_image = screenshot()
            if large_image is None:
                logger.warning("重新截图失败，跳过jiachengif处理")
            elif not jiachengif.appeear_on(large_image, queue):
                logger.info("jiachengif弹窗已消失，无需处理")
            else:
                # jiachengif仍然存在，寻找并点击jiachengif_1按钮
                if jiachengif_1.appeear_on(large_image, queue):
                    logger.info("找到jiachengif_1按钮，点击关闭加成弹窗")
                    if jiachengif_1.appeear_on_then_click(large_image, queue):
                        sleep(1.0)  # 点击后等待1秒
                        logger.info("已关闭加成弹窗")
                else:
                    logger.info("未找到jiachengif_1按钮，点击固定坐标")
                    points = generate_normal_point(355, 294, 455, 334)
                    tap(points[0], points[1])
                    sleep(1.0)  # 点击后等待1秒
        
        self.transition_to(FangkaState.JIYANG_LOOP)
    
    def _handle_find_liao(self):
        """处理找到liao按钮"""
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            return
        
        # 尝试点击各种liao按钮（与寄养任务保持一致）
        if liao20.appeear_on_then_click(large_image, queue):
            logger.info("点击liao20按钮")
            sleep(2)
            self.transition_to(FangkaState.FIND_JIEJIE)
        elif liao16.appeear_on_then_click(large_image, queue):
            logger.info("点击liao16按钮")
            sleep(2)
            self.transition_to(FangkaState.FIND_JIEJIE)
        elif liao15.appeear_on_then_click(large_image, queue):
            logger.info("点击liao15按钮")
            sleep(2)
            self.transition_to(FangkaState.FIND_JIEJIE)
        elif liao12.appeear_on_then_click(large_image, queue):
            logger.info("点击liao12按钮")
            sleep(2)
            self.transition_to(FangkaState.FIND_JIEJIE)
        elif liao11.appeear_on_then_click(large_image, queue):
            logger.info("点击liao11按钮")
            sleep(2)
            self.transition_to(FangkaState.FIND_JIEJIE)
        elif liao10.appeear_on_then_click(large_image, queue):
            logger.info("点击liao10按钮")
            sleep(2)
            self.transition_to(FangkaState.FIND_JIEJIE)
        elif liao.appeear_on_then_click(large_image, queue):
            logger.info("点击liao按钮")
            sleep(2)
            self.transition_to(FangkaState.FIND_JIEJIE)
        elif liao1.appeear_on_then_click(large_image, queue):
            logger.info("点击liao1按钮")
            sleep(2)
            self.transition_to(FangkaState.FIND_JIEJIE)
        elif liao2.appeear_on_then_click(large_image, queue):
            logger.info("点击liao2按钮")
            sleep(2)
            self.transition_to(FangkaState.FIND_JIEJIE)
        elif tag6.appeear_on_then_click(large_image, queue):
            logger.info("点击tag6按钮")
            sleep(2)
            self.transition_to(FangkaState.FIND_JIEJIE)
        elif liao3.appeear_on_then_click(large_image, queue):
            logger.info("点击liao3按钮")
            sleep(2)
            self.transition_to(FangkaState.FIND_JIEJIE)

        else:
            # 如果liao按钮消失了，回退到寄养循环
            logger.warning("liao按钮消失，回退到寄养循环")
            self.rollback_state()
    
    def _handle_find_jiejie(self):
        """寻找jiejie按钮"""
        attempts = self.state_data.get('jiejie_attempts', 0)
        if attempts >= self.max_attempts_per_state:
            logger.error(f"寻找jiejie按钮超时({attempts}次尝试)，可能界面状态不正确")
            # 保存失败截图用于调试
            try:
                debug_image = screenshot()
                if debug_image is not None:
                    import cv2
                    cv2.imwrite(f"debug_jiejie_failed_{attempts}.png", debug_image)
                    logger.info(f"已保存jiejie查找失败的调试截图: debug_jiejie_failed_{attempts}.png")
            except Exception as e:
                logger.debug(f"保存调试截图失败: {e}")
            
            self.state_data['jiejie_attempts'] = 0
            # 增加更多回退次数，避免死循环
            self.state_data['jiejie_rollback_count'] = self.state_data.get('jiejie_rollback_count', 0) + 1
            
            if self.state_data['jiejie_rollback_count'] >= 3:
                logger.error("jiejie按钮查找失败次数过多，直接转到失败状态")
                self.transition_to(FangkaState.FAILED)
                return
            
            logger.warning(f"回退到寄养循环 (第{self.state_data['jiejie_rollback_count']}次)")
            self.rollback_state()
            return
        
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            self.state_data['jiejie_attempts'] = attempts + 1
            return
        
        # 使用更低的阈值尝试寻找jiejie按钮
        if jiejie.find_template_no_click(large_image, threshold=0.7):
            logger.info(f"找到jiejie按钮，点击进入 (第{attempts + 1}次尝试)")
            if jiejie.appeear_on_then_click(large_image, queue):
                sleep(2)
                self.state_data['jiejie_attempts'] = 0
                self.state_data['jiejie_rollback_count'] = 0  # 成功时重置回退计数
                self.transition_to(FangkaState.FIND_TAG)
                return
        
        # 每5次尝试输出一次调试信息
        if (attempts + 1) % 5 == 0:
            logger.debug(f"jiejie按钮查找中... ({attempts + 1}/{self.max_attempts_per_state})")
        
        sleep(1)
        self.state_data['jiejie_attempts'] = attempts + 1
    
    def _handle_find_tag(self):
        """寻找tag按钮并持续点击，直到找到quanbu按钮"""
        attempts = self.state_data.get('tag_attempts', 0)
        if attempts >= self.max_attempts_per_state:
            logger.error("寻找tag按钮超时，回退到上一状态")
            self.state_data['tag_attempts'] = 0
            self.rollback_state()
            return
        
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            self.state_data['tag_attempts'] = attempts + 1
            return
        
        # 先检查是否已经找到quanbu按钮，如果找到就直接进入下一状态
        if fk_quanbu.appeear_on(large_image, queue):
            logger.info("✅ 检测到fk_quanbu按钮，已成功进入结界卡界面")
            self.state_data['tag_attempts'] = 0
            self.transition_to(FangkaState.WAIT_QUANBU)
            return
        
        # 如果还没有quanbu按钮，继续寻找并点击tag按钮
        if tag.appeear_on(large_image, queue):
            logger.info("✅ 找到tag按钮，点击并继续寻找quanbu")

            # 直接点击指定区域 (671,234) 到 (692,298)
            logger.info("🎴 点击结界卡区域 (671,234)-(692,298)")
            jiejieka_points = generate_normal_point(671, 234, 692, 298)
            tap(jiejieka_points[0], jiejieka_points[1])
            sleep(2)
            
            # 点击后立即检查是否出现了quanbu按钮
            check_image = screenshot()
            if check_image is not None and fk_quanbu.appeear_on(check_image, queue):
                logger.info("✅ 点击后检测到fk_quanbu按钮，进入下一状态")
                self.state_data['tag_attempts'] = 0
                self.transition_to(FangkaState.WAIT_QUANBU)
                return
            
            # 不转换状态，继续在当前状态循环，直到找到quanbu
            return
        
        # 如果没找到tag，也直接寻找quanbu按钮（可能界面已经跳转了）
        logger.info("未找到tag按钮，直接寻找quanbu按钮")
        sleep(1)
        self.state_data['tag_attempts'] = attempts + 1
    
    def _handle_click_jiejieka(self):
        """点击结界卡按钮"""
        attempts = self.state_data.get('jiejieka_attempts', 0)
        if attempts >= self.max_attempts_per_state:
            logger.error("点击结界卡按钮超时，回退到寻找tag")
            self.state_data['jiejieka_attempts'] = 0
            self.rollback_state()
            return
        
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            self.state_data['jiejieka_attempts'] = attempts + 1
            return
        
        logger.info("🎴 寻找并点击结界卡按钮")
        if fk_jiejieka.appeear_on_then_click(large_image, queue):
            logger.info("成功点击结界卡按钮")
            sleep(2)
            self.state_data['jiejieka_attempts'] = 0
            self.transition_to(FangkaState.WAIT_QUANBU)
        else:
            sleep(1)
            self.state_data['jiejieka_attempts'] = attempts + 1
    
    def _handle_wait_quanbu(self):
        """等待全部按钮出现"""
        attempts = self.state_data.get('quanbu_attempts', 0)
        if attempts >= self.max_attempts_per_state:
            logger.error("等待全部按钮超时，回退到寻找tag")
            self.state_data['quanbu_attempts'] = 0
            self.rollback_state()
            return
        
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            self.state_data['quanbu_attempts'] = attempts + 1
            return
        
        # 使用多尺度匹配检测quanbu按钮
        found, click_point = enhanced_button_detection(large_image, fk_quanbu, threshold=0.75)
        if found:
            logger.info("✅ 检测到fk_quanbu按钮，已成功进入结界卡界面")
            self.state_data['quanbu_attempts'] = 0
            self.transition_to(FangkaState.HANDLE_XIEXIA)
        else:
            sleep(1)
            self.state_data['quanbu_attempts'] = attempts + 1
    
    def _handle_xiexia(self):
        """处理卸下按钮"""
        attempts = self.state_data.get('xiexia_attempts', 0)
        xiexia_click_count = self.state_data.get('xiexia_click_count', 0)  # 点击卸下按钮的次数
        
        # 如果已经点击3次卸下按钮仍然存在，使用错误码管理
        if xiexia_click_count >= 3:
            logger.error(f"❌ 已点击{xiexia_click_count}次卸下按钮，按钮仍然存在")
            self.error_code = ErrorCode.FANGKA_UNLOAD_FAIL
            self.error_msg = f"卸下按钮点击{xiexia_click_count}次仍存在"
            self.transition_to(FangkaState.FAILED)
            return
        
        if attempts >= self.max_attempts_per_state:
            logger.error("处理卸下按钮超时，回退到等待quanbu")
            self.state_data['xiexia_attempts'] = 0
            self.rollback_state()
            return
        
        # 机制1：先检查是否已有激活的卡片
        if not self.state_data.get('time_checked', False):
            logger.info("🔍 检查是否已有激活的结界卡...")
            
            try:
                from module.base.method.adb import screenshot_area
                # OCR识别时间区域
                time_image = screenshot_area((697, 196, 764, 220))
                
                if time_image is not None:
                    ocr_result = v4timeocrfangka(time_image)
                    logger.info(f"📝 OCR原始结果: {ocr_result}")
                    
                    # 解析时间
                    remaining_hours = parse_ocr_time(ocr_result)
                    
                    # 检查是否启用调试模式
                    fangka_time_ocr_debug = False
                    try:
                        import json
                        import os
                        config_path = "C:/data/config/multi_emulator_config.json"
                        if os.path.exists(config_path):
                            with open(config_path, 'r', encoding='utf-8') as f:
                                config = json.load(f)
                            fangka_time_ocr_debug = config.get('debug', {}).get('fangka_time_ocr_debug', False)
                            if isinstance(fangka_time_ocr_debug, str):
                                fangka_time_ocr_debug = fangka_time_ocr_debug.lower() == 'true'
                    except Exception as e:
                        logger.warning(f"读取调试配置失败: {e}")
                    
                    if remaining_hours is not None and remaining_hours > 0:
                        # 已有激活的卡片
                        logger.info(f"✅ 检测到已激活卡片，剩余时间: {remaining_hours}小时")
                        
                        # 如果启用调试模式，弹窗确认
                        if fangka_time_ocr_debug:
                            logger.info("🔍 放卡时间OCR调试模式已启用，弹窗确认")
                            
                            # 保存OCR截图供调试
                            try:
                                import cv2
                                from datetime import datetime
                                debug_dir = "C:/data/debug/fangka_ocr"
                                if not os.path.exists(debug_dir):
                                    os.makedirs(debug_dir)
                                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                                debug_path = os.path.join(debug_dir, f"fangka_time_{timestamp}.png")
                                cv2.imwrite(debug_path, time_image)
                                logger.info(f"📸 OCR调试截图已保存: {debug_path}")
                            except Exception as e:
                                logger.warning(f"保存调试截图失败: {e}")
                            
                            # 显示确认对话框
                            from tkinter import messagebox, Tk
                            try:
                                root = Tk()
                                root.withdraw()  # 隐藏主窗口
                                root.attributes('-topmost', True)  # 置顶
                                
                                message = (
                                    f"放卡时间OCR识别结果：\n\n"
                                    f"原始OCR文本: {ocr_result}\n"
                                    f"解析剩余时间: {remaining_hours} 小时\n\n"
                                    f"检测到已有激活的结界卡。\n"
                                    f"是否继续放卡？\n\n"
                                    f"点击「是」：继续放卡（覆盖现有卡片）\n"
                                    f"点击「否」：跳过放卡，10小时后重试"
                                )
                                
                                result = messagebox.askyesno(
                                    "放卡时间OCR调试", 
                                    message,
                                    parent=root
                                )
                                
                                root.destroy()
                                
                                if not result:
                                    # 用户选择否，跳过放卡，使用错误码管理
                                    logger.info("👤 用户选择跳过放卡")
                                    self.error_code = ErrorCode.FANGKA_USER_CANCEL
                                    self.error_msg = "用户选择跳过放卡"
                                    self.transition_to(FangkaState.FAILED)
                                    return
                                else:
                                    logger.info("👤 用户选择继续放卡")
                                    # 继续正常放卡流程
                                    
                            except Exception as e:
                                logger.error(f"显示确认对话框失败: {e}")
                                # 如果对话框失败，默认跳过放卡
                                logger.info(f"📌 默认跳过放卡流程")
                                self.state_data['activated_hours'] = remaining_hours
                                self.state_data['skip_activation'] = True
                                self.state_data['selected_card'] = "已激活卡片（跳过放卡）"
                                self.transition_to(FangkaState.UPDATE_TIME)
                                return
                        else:
                            # 非调试模式，直接跳过放卡
                            logger.info(f"📌 跳过放卡流程，直接使用已有卡片时间")
                            self.state_data['activated_hours'] = remaining_hours
                            self.state_data['skip_activation'] = True
                            self.state_data['selected_card'] = "已激活卡片（跳过放卡）"
                            self.transition_to(FangkaState.UPDATE_TIME)
                            return
                            
                    elif remaining_hours == 0:
                        logger.info("⏰ 检测到时间为00:00:00，需要放新卡")
                        
                        # 调试模式下也显示00:00:00的情况
                        if fangka_time_ocr_debug:
                            from tkinter import messagebox, Tk
                            try:
                                root = Tk()
                                root.withdraw()
                                root.attributes('-topmost', True)
                                
                                messagebox.showinfo(
                                    "放卡时间OCR调试",
                                    f"OCR识别结果：\n\n"
                                    f"原始文本: {ocr_result}\n"
                                    f"解析结果: 00:00:00\n\n"
                                    f"需要放置新卡片，继续执行。",
                                    parent=root
                                )
                                root.destroy()
                            except Exception as e:
                                logger.warning(f"显示调试信息失败: {e}")
                                
                    else:
                        # remaining_hours为None，表示parse_ocr_time返回了None
                        # 需要判断是完全没有识别到内容，还是识别到了但解析失败
                        # v4timeocrfangka在没有识别到内容时返回空字符串""
                        if not ocr_result or ocr_result.strip() == "":
                            # OCR没有识别到任何内容，说明没有放卡，需要继续放卡
                            logger.info("📝 OCR未识别到任何内容，说明没有放卡，继续执行放卡流程")
                            
                            # 调试模式下显示无内容情况
                            if fangka_time_ocr_debug:
                                from tkinter import messagebox, Tk
                                try:
                                    root = Tk()
                                    root.withdraw()
                                    root.attributes('-topmost', True)
                                    
                                    messagebox.showinfo(
                                        "放卡时间OCR调试",
                                        f"OCR识别结果：\n\n"
                                        f"原始文本: (空)\n"
                                        f"解析结果: 无内容\n\n"
                                        f"未检测到任何时间信息，说明没有放卡。\n"
                                        f"将继续执行放卡流程。",
                                        parent=root
                                    )
                                    root.destroy()
                                except Exception as e:
                                    logger.warning(f"显示调试信息失败: {e}")
                            # 不设置skip_activation，让流程继续
                        else:
                            # 检查OCR结果是否只包含0和冒号（可能的空时间识别）
                            import re
                            # 移除所有0和冒号（包括中英文冒号）以及空格
                            cleaned_result = re.sub(r'[0０oO:：\s]', '', ocr_result)
                            
                            if cleaned_result == "":
                                # OCR结果只包含0、冒号和空格，认为是空时间，需要继续放卡
                                logger.info(f"📝 OCR结果只包含0和冒号: '{ocr_result}'，认为没有放卡，继续执行放卡流程")
                                
                                # 调试模式下显示
                                if fangka_time_ocr_debug:
                                    from tkinter import messagebox, Tk
                                    try:
                                        root = Tk()
                                        root.withdraw()
                                        root.attributes('-topmost', True)
                                        
                                        messagebox.showinfo(
                                            "放卡时间OCR调试",
                                            f"OCR识别结果：\n\n"
                                            f"原始文本: {ocr_result}\n"
                                            f"解析结果: 只包含0和冒号\n\n"
                                            f"识别结果只包含0和冒号，认为没有放卡。\n"
                                            f"将继续执行放卡流程。",
                                            parent=root
                                        )
                                        root.destroy()
                                    except Exception as e:
                                        logger.warning(f"显示调试信息失败: {e}")
                                # 不设置skip_activation，让流程继续
                            else:
                                # OCR识别到了内容但无法解析时间格式，可能是识别错误
                                logger.warning(f"⚠️ OCR识别到内容但无法解析时间格式: {ocr_result}")
                                logger.warning("可能是识别错误，跳过放卡，10小时后重试")
                                
                                # 调试模式下显示识别错误情况
                                if fangka_time_ocr_debug:
                                    from tkinter import messagebox, Tk
                                    try:
                                        root = Tk()
                                        root.withdraw()
                                        root.attributes('-topmost', True)
                                        
                                        result = messagebox.askyesno(
                                            "放卡时间OCR调试",
                                            f"OCR识别结果：\n\n"
                                            f"原始文本: {ocr_result}\n"
                                            f"解析结果: 无法解析\n\n"
                                            f"OCR识别到内容但无法解析为时间格式。\n"
                                            f"可能是识别错误。\n\n"
                                            f"是否继续放卡？\n"
                                            f"点击「是」：继续放卡\n"
                                            f"点击「否」：跳过放卡，10小时后重试",
                                            parent=root
                                        )
                                        root.destroy()
                                        
                                        if result:
                                            logger.info("👤 用户选择继续放卡（忽略识别错误）")
                                            # 不设置skip_activation，让流程继续
                                            return
                                    except Exception as e:
                                        logger.warning(f"显示确认对话框失败: {e}")
                                
                                self.error_code = ErrorCode.FANGKA_OCR_FAIL
                                self.error_msg = f"OCR识别失败: {ocr_result}"
                                self.transition_to(FangkaState.FAILED)
                                return
                else:
                    logger.warning("⚠️ 无法获取时间区域截图")
                    self.error_code = ErrorCode.FANGKA_SCREENSHOT_FAIL
                    self.error_msg = "无法获取时间区域截图"
                    self.transition_to(FangkaState.FAILED)
                    return

            except Exception as e:
                logger.error(f"❌ 时间检查过程出错: {e}")
                self.error_code = ErrorCode.FANGKA_CHECK_ERROR
                self.error_msg = f"时间检查异常: {e}"
                self.transition_to(FangkaState.FAILED)
                return
            
            self.state_data['time_checked'] = True
        
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            self.state_data['xiexia_attempts'] = attempts + 1
            return
        
        # 使用多尺度匹配检测xiexia按钮
        found, click_point = enhanced_button_detection(large_image, fk_xiexia, threshold=0.75)
        if found:
            xiexia_click_count += 1
            self.state_data['xiexia_click_count'] = xiexia_click_count
            logger.info(f"✅ 检测到卸下按钮，第{xiexia_click_count}次点击")
            tap(click_point[0], click_point[1])
            sleep(2)  # 增加等待时间，让界面有足够时间响应
            
            # 重新截图检查卸下按钮是否还存在
            check_image = screenshot()
            if check_image is not None:
                still_exists, _ = enhanced_button_detection(check_image, fk_xiexia, threshold=0.75)
                if still_exists and xiexia_click_count >= 3:
                    logger.warning(f"⚠️ 点击{xiexia_click_count}次后卸下按钮仍存在")
                    # 递归调用自己，会在函数开头检查次数并处理
                    self._handle_xiexia()
                    return
                elif not still_exists:
                    logger.info("✅ 卸下按钮已消失，继续流程")
                    self.state_data['xiexia_attempts'] = 0
                    self.state_data['xiexia_click_count'] = 0  # 重置点击次数
                    self.transition_to(FangkaState.HANDLE_QUEREN)
                    return
            
            # 如果无法检查，继续原流程
            self.state_data['xiexia_attempts'] = 0
            self.transition_to(FangkaState.HANDLE_QUEREN)
        else:
            # 如果没有找到卸下按钮，直接进入设置排序状态
            logger.info("未找到卸下按钮，直接进入设置排序状态")
            self.state_data['xiexia_attempts'] = 0
            self.transition_to(FangkaState.SET_ORDER)
    
    def _handle_queren(self):
        """处理确认按钮"""
        attempts = self.state_data.get('queren_attempts', 0)
        if attempts >= self.max_attempts_per_state:
            logger.error("处理确认按钮超时，回退到处理卸下")
            self.state_data['queren_attempts'] = 0
            self.rollback_state()
            return
        
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            self.state_data['queren_attempts'] = attempts + 1
            return
        
        # 使用多尺度匹配检测queren按钮
        found, click_point = enhanced_button_detection(large_image, fk_queren, threshold=0.75)
        if found:
            logger.info("✅ 检测到确认按钮，点击")
            tap(click_point[0], click_point[1])
            sleep(1)
            self.state_data['queren_attempts'] = 0
            self.transition_to(FangkaState.SET_ORDER)
        else:
            sleep(1)
            self.state_data['queren_attempts'] = attempts + 1
    
    def _handle_set_order(self):
        """设置排序方式"""
        attempts = self.state_data.get('order_attempts', 0)
        if attempts >= self.max_attempts_per_state:
            logger.error("设置排序超时，回退到处理确认")
            self.state_data['order_attempts'] = 0
            self.rollback_state()
            return
        
        # 如果排序方式不是"从低到高"，直接跳过
        if self.ji.fangka_order != "从低到高":
            logger.info("排序方式不是'从低到高'，跳过排序设置")
            self.transition_to(FangkaState.SELECT_TYPE)
            return
        
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            self.state_data['order_attempts'] = attempts + 1
            return
        
        # 使用多尺度匹配寻找升序按钮
        found, click_point = enhanced_button_detection(large_image, fk_shengxu, threshold=0.75)
        if found:
            logger.info("✅ 找到升序按钮，设置排序为从低到高")
            tap(click_point[0], click_point[1])
            sleep(1)
            self.state_data['order_attempts'] = 0
            self.transition_to(FangkaState.SELECT_TYPE)
        else:
            sleep(1)
            self.state_data['order_attempts'] = attempts + 1
    
    def _handle_select_type(self):
        """选择结界卡类型"""
        attempts = self.state_data.get('type_attempts', 0)
        if attempts >= self.max_attempts_per_state:
            logger.error("选择类型超时，回退到设置排序")
            self.state_data['type_attempts'] = 0
            self.rollback_state()
            return
        
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            self.state_data['type_attempts'] = attempts + 1
            return
        
        # 如果还没点击全部按钮，先点击全部
        if not self.state_data.get('clicked_quanbu', False):
            found, click_point = enhanced_button_detection(large_image, fk_quanbu, threshold=0.75)
            if found:
                logger.info("✅ 点击全部按钮")
                tap(click_point[0], click_point[1])
                sleep(1)
                self.state_data['clicked_quanbu'] = True
                return
        
        # 根据类型选择对应按钮
        type_button_map = {
            "太鼓": fk_taigu,
            "斗鱼": fk_douyu
        }
        
        target_button = type_button_map.get(self.ji.fangka_type)
        if not target_button:
            logger.error(f"❌ 未支持的结界卡类型: {self.ji.fangka_type}")
            self.transition_to(FangkaState.FAILED)
            return
        
        found, click_point = enhanced_button_detection(large_image, target_button, threshold=0.75)
        if found:
            logger.info(f"✅ 选择结界卡类型: {self.ji.fangka_type}")
            tap(click_point[0], click_point[1])
            sleep(1)
            self.state_data['type_attempts'] = 0
            self.state_data['clicked_quanbu'] = False  # 重置状态
            self.transition_to(FangkaState.SELECT_CARD)
        else:
            sleep(1)
            self.state_data['type_attempts'] = attempts + 1
    
    def _handle_select_card(self):
        """选择具体结界卡"""
        attempts = self.state_data.get('card_attempts', 0)
        
        if attempts >= self.max_attempts_per_state:
            logger.error("选择卡片超时，回退到选择类型")
            self.state_data['card_attempts'] = 0
            self.rollback_state()
            return
        
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            self.state_data['card_attempts'] = attempts + 1
            return
        
        # 根据类型和范围生成可能的按钮列表
        target_buttons = []
        
        if self.ji.fangka_type == "太鼓":
            button_map = {
                1: fk_1xtg, 2: fk_2xtg, 3: fk_3xtg, 4: fk_4xtg, 5: fk_5xtg, 6: fk_6xtg
            }
        elif self.ji.fangka_type == "斗鱼":
            button_map = {
                1: fk_1xdy, 2: fk_2xdy, 3: fk_3xdy, 4: fk_4xdy, 5: fk_5xdy, 6: fk_6xdy
            }
        else:
            logger.error(f"❌ 不支持的结界卡类型: {self.ji.fangka_type}")
            self.transition_to(FangkaState.FAILED)
            return
        
        # 机制2：全局卡片检测 - 检查是否有任何卡片
        if not self.state_data.get('global_card_checked', False):
            logger.info("🔍 执行全局卡片检测...")
            all_cards_detected = []
            
            # 检测所有类型的卡片（太鼓和斗鱼）
            all_tg_buttons = [(1, fk_1xtg), (2, fk_2xtg), (3, fk_3xtg), (4, fk_4xtg), (5, fk_5xtg), (6, fk_6xtg)]
            all_dy_buttons = [(1, fk_1xdy), (2, fk_2xdy), (3, fk_3xdy), (4, fk_4xdy), (5, fk_5xdy), (6, fk_6xdy)]
            
            for multiplier, button in all_tg_buttons:
                if button:
                    found, _ = enhanced_button_detection(large_image, button, threshold=0.75)
                    if found:
                        all_cards_detected.append(f"{multiplier}x太鼓")
            
            for multiplier, button in all_dy_buttons:
                if button:
                    found, _ = enhanced_button_detection(large_image, button, threshold=0.75)
                    if found:
                        all_cards_detected.append(f"{multiplier}x斗鱼")
            
            if not all_cards_detected:
                logger.warning("⚠️ 机制2触发：未检测到任何卡片")
                self.error_code = ErrorCode.FANGKA_NO_CARD
                self.error_msg = "未检测到任何可用卡片"
                self.transition_to(FangkaState.FAILED)
                return
            else:
                logger.info(f"✅ 检测到卡片: {all_cards_detected}")
            
            self.state_data['global_card_checked'] = True
        
        # 根据排序方式生成目标按钮列表
        if getattr(self.ji, 'fangka_order', '从高到低') == "从低到高":
            # 从低到高：fangka_min是最低星级，fangka_max是最高星级
            actual_min = self.ji.fangka_min
            actual_max = self.ji.fangka_max
            multiplier_range = range(actual_min, actual_max + 1)
            logger.info(f"📊 排序方式: 从低到高，范围: {actual_min}x-{actual_max}x，优先级: {list(multiplier_range)}")
        else:
            # 从高到低：fangka_min实际是最高星级，fangka_max实际是最低星级（交换了）
            actual_max = self.ji.fangka_min  # min字段存的是最高星级
            actual_min = self.ji.fangka_max  # max字段存的是最低星级
            multiplier_range = range(actual_max, actual_min - 1, -1)
            logger.info(f"📊 排序方式: 从高到低，范围: {actual_max}x-{actual_min}x，优先级: {list(multiplier_range)}")
        
        for multiplier in multiplier_range:
            if multiplier in button_map:
                target_buttons.append((multiplier, button_map[multiplier]))
        
        logger.info(f"🎯 寻找目标卡片: {[f'{m}x{self.ji.fangka_type}' for m, _ in target_buttons]}")
        
        # 检测当前页面的所有卡片
        current_page_cards = []
        all_possible_buttons = []
        
        # 构建所有可能的卡片按钮（用于检测当前页面）
        if self.ji.fangka_type == "太鼓":
            all_possible_buttons = [(1, fk_1xtg), (2, fk_2xtg), (3, fk_3xtg), (4, fk_4xtg), (5, fk_5xtg), (6, fk_6xtg)]
        elif self.ji.fangka_type == "斗鱼":
            all_possible_buttons = [(1, fk_1xdy), (2, fk_2xdy), (3, fk_3xdy), (4, fk_4xdy), (5, fk_5xdy), (6, fk_6xdy)]
        
        # 检测当前页面存在的卡片
        for multiplier, button in all_possible_buttons:
            if button:  # 跳过None按钮
                found, click_point = enhanced_button_detection(large_image, button, threshold=0.75)
                if found:
                    current_page_cards.append(multiplier)
        
        logger.info(f"📄 当前页面检测到的卡片: {sorted(current_page_cards, reverse=True)}")
        
        # 按优先级顺序寻找并点击第一个找到的目标卡片
        for multiplier, button in target_buttons:
            found, click_point = enhanced_button_detection(large_image, button, threshold=0.75)
            logger.debug(f"🔍 检测 {multiplier}x{self.ji.fangka_type}: found={found}, 当前页面有: {current_page_cards}")
            if found:
                # 验证：只有当前页面确实存在该卡片时才选择
                if multiplier in current_page_cards:
                    logger.info(f"✅ 找到目标卡片 {multiplier}x{self.ji.fangka_type}，立即选择")
                    tap(click_point[0], click_point[1])
                    sleep(1)
                    self.state_data['card_attempts'] = 0
                    self.state_data['selected_card'] = f"{multiplier}x{self.ji.fangka_type}"
                    self.transition_to(FangkaState.OCR_AND_ACTIVATE)
                    return
                else:
                    logger.warning(f"⚠️ 模板匹配检测到 {multiplier}x{self.ji.fangka_type}，但当前页面实际没有该卡片，跳过")
                    continue
        
        # 机制3和机制4：判断是否超出目标范围
        if current_page_cards:
            if getattr(self.ji, 'fangka_order', '从高到低') == "从低到高":
                # 机制3：从低到高排序，如果当前页面最低星级都高于目标最高星级
                min_current_star = min(current_page_cards)
                actual_max_target = self.ji.fangka_max  # 正常的max就是最高星级
                if min_current_star > actual_max_target:
                    logger.warning(f"⚠️ 机制3触发：当前页面最低星级({min_current_star}x)高于目标最高星级({actual_max_target}x)")
                    self.error_code = ErrorCode.FANGKA_OVER_HIGH
                    self.error_msg = f"卡片超限(高星): 页面最低{min_current_star}x > 目标最高{actual_max_target}x"
                    self.transition_to(FangkaState.FAILED)
                    return
            else:
                # 机制4：从高到低排序，如果当前页面最高星级都低于目标最低星级
                max_current_star = max(current_page_cards)
                actual_min_target = self.ji.fangka_max  # 从高到低时，max字段存的是最低星级
                if max_current_star < actual_min_target:
                    logger.warning(f"⚠️ 机制4触发：当前页面最高星级({max_current_star}x)低于目标最低星级({actual_min_target}x)")
                    self.error_code = ErrorCode.FANGKA_OVER_LOW
                    self.error_msg = f"卡片超限(低星): 页面最高{max_current_star}x < 目标最低{actual_min_target}x"
                    self.transition_to(FangkaState.FAILED)
                    return
        
        # 没有最大下滑次数限制，继续下滑寻找
        logger.info("🔄 未找到目标卡片，下滑寻找更多卡片")
        swipe_down()
        sleep(1.2)  # 减少下拉延时，加快寻找速度
        # 不增加card_attempts，因为这是正常的寻找过程
    
    def _handle_ocr_and_activate(self):
        """OCR识别并激活"""
        attempts = self.state_data.get('ocr_attempts', 0)
        if attempts >= self.max_attempts_per_state:
            logger.error("OCR识别和激活超时，回退到选择卡片")
            self.state_data['ocr_attempts'] = 0
            self.rollback_state()
            return
        
        try:
            from module.base.method.adb import screenshot_area
            from module.ocr.ocr import ocr_easyocr
            import re
            
            # OCR识别指定区域的时间
            time_image = screenshot_area((697, 196, 764, 220))
            if time_image is None:
                sleep(1)
                self.state_data['ocr_attempts'] = attempts + 1
                return
            
            # OCR识别
            ocr_result = v4timeocrfangka(time_image)
            logger.info(f"OCR原始结果: {ocr_result}")

            
            if ocr_result:
                # 查找"xx小时"格式
                match = re.search(r'(\d+)小时', ocr_result)
                if match:
                    hours = int(match.group(1))
                    logger.info(f"✅ 识别到激活时间: {hours}小时")

                    # 点击激活按钮
                    large_image = screenshot()
                    if large_image is not None:
                        found, click_point = enhanced_button_detection(large_image, fk_jihuo, threshold=0.75)
                        if found:
                            logger.info("✅ 点击激活按钮")
                            tap(click_point[0], click_point[1])
                            sleep(2)
                            self.state_data['ocr_attempts'] = 0
                            self.state_data['activated_hours'] = hours
                            self.transition_to(FangkaState.CONFIRM_ACTIVATION)
                            return

                    logger.error("❌ 未找到激活按钮")


            
            sleep(1)
            self.state_data['ocr_attempts'] = attempts + 1
            
        except Exception as e:
            logger.error(f"❌ OCR识别过程出错: {e}")
            sleep(1)
            self.state_data['ocr_attempts'] = attempts + 1
    
    def _handle_confirm_activation(self):
        """确认激活 - 检查并点击fk_queren_1确认按钮"""
        attempts = self.state_data.get('confirm_attempts', 0)
        if attempts >= self.max_attempts_per_state:
            logger.error("确认激活超时，回退到OCR激活")
            self.state_data['confirm_attempts'] = 0
            self.rollback_state()
            return
        
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            self.state_data['confirm_attempts'] = attempts + 1
            return
        
        # 首先导入fk_queren_1按钮
        try:
            from module.jiyang.asserts import fk_queren_1
        except ImportError:
            logger.warning("无法导入fk_queren_1按钮，可能图片文件不存在，跳过确认步骤")
            self.transition_to(FangkaState.UPDATE_TIME)
            return
        
        # 检查是否存在fk_queren_1确认按钮
        found, click_point = enhanced_button_detection(large_image, fk_queren_1, threshold=0.75)
        if found:
            logger.info("✅ 找到fk_queren_1确认按钮，点击确认")
            tap(click_point[0], click_point[1])
            sleep(2)
            self.state_data['confirm_attempts'] = 0
            self.transition_to(FangkaState.UPDATE_TIME)
        else:
            # 如果没有找到确认按钮，可能已经完成激活，直接进入更新时间
            logger.info("未找到fk_queren_1确认按钮，可能激活已完成，进入更新时间")
            self.state_data['confirm_attempts'] = attempts + 1
            
            # 如果尝试次数超过3次还没找到，就直接进入更新时间状态
            if attempts >= 3:
                logger.info("多次未找到确认按钮，认为激活已完成")
                self.state_data['confirm_attempts'] = 0
                self.transition_to(FangkaState.UPDATE_TIME)
            else:
                sleep(1)
    
    def _handle_update_time(self):
        """更新时间"""
        try:
            activated_hours = self.state_data.get('activated_hours', 0)
            selected_card = self.state_data.get('selected_card', 'unknown')

            from datetime import datetime, timedelta
            next_time = datetime.now() + timedelta(hours=activated_hours)

            logger.info(f"✅ 放卡任务完成")
            logger.info(f"   - 选择的卡片: {selected_card}")
            logger.info(f"   - 激活时长: {activated_hours}小时")
            logger.info(f"   - 下次放卡时间: {next_time.strftime('%Y-%m-%d %H:%M')}")

            # 将激活小时数存储到全局变量中
            global last_fangka_activated_hours
            last_fangka_activated_hours = activated_hours

            self.transition_to(FangkaState.CLOSE_GAME)

        except Exception as e:
            logger.error(f"❌ 更新时间失败: {e}")
            self.transition_to(FangkaState.FAILED)
    
    def _handle_close_game(self):
        """关闭游戏"""
        try:
            from module.base.method.adb import close_yys
            from module.base.utils import adb_delete_folder
            
            # 最终截图保存功能已移除
            
            logger.info("🔄 关闭游戏")
            close_yys()
            adb_delete_folder()
            logger.info("✅ 游戏关闭成功")
            
        except Exception as e:
            logger.warning(f"⚠️ 关闭游戏过程出现问题: {e}")
            logger.info("但放卡核心任务已完成，仍视为成功")
        
        # 无论关闭游戏是否成功，都转到成功状态，因为放卡任务已完成
        self.transition_to(FangkaState.SUCCESS)
    
    def _handle_success(self):
        """处理成功状态"""
        logger.info("🎉 状态机执行成功")
        # 保持在成功状态
    
    def _handle_failed(self):
        """处理失败状态"""
        logger.error(f"❌ 状态机执行失败，错误码: {self.error_code}, 错误消息: {self.error_msg}")

        # 对于所有失败情况，关闭游戏并清理数据
        try:
            from module.base.method.adb import close_yys
            from module.base.method.device_aware_utils import adb_delete_folder_device
            logger.info("关闭游戏并清理数据")
            close_yys()
            sleep(1)
            adb_delete_folder_device()
        except Exception as e:
            logger.error(f"清理游戏失败: {e}")

        # 保持在失败状态


def run_fangka_with_state_machine(ji) -> int:
    """使用状态机运行放卡任务的启动流程
    
    Returns:
        int: 0表示成功，其他值表示具体错误码（如4表示退寮）
    """
    state_machine = FangkaStateMachine(ji)
    return state_machine.run()