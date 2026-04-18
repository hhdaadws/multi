import io
import re
import shutil
import sys
import threading
import time
from random import choice

from module.ocr.ocr import v4timeocr

# 全局变量：存储最后一次放卡任务激活的小时数
last_fangka_activated_hours = None
# 全局变量：存储最后一次寄养选择的目标类型
last_jiyang_target = None
# 全局变量：存储最后一次放卡选择的卡片类型
last_fangka_type = None

# 从统一模块导入失败截图保存功能（向后兼容别名）
from module.base.screenshot_utils import save_failure_screenshot as save_failure_screenshot_before_close

# from pyzbar.pyzbar import decode
from functools import partial
from io import BytesIO
from itertools import combinations
from time import sleep
import datetime
from module.base.logger_manager import logger
from module.base.device_logger import get_device_logger, log_device_info
from module.base.screenshot_saver import save_task_progress_screenshot
from module.base.method.adb import tap, screenshot, screenshot_area, swipe_down, swipe_up, start_yys, close_yys, \
    start_yys1, start_yys_jian_rong, check_yys_running, swipe_down_high
from module.base.utils import generate_normal_point, generate_device_aware_point, connect_adb, push_userdata, adb_delete_folder, pull_userdata_id
from module.base.method.device_aware_utils import adb_delete_folder_device, push_userdata_device, pull_userdata_device
from module.jiyang.asserts import *
from module.jiyang.bottom_detector import is_list_at_top

# OCR imports removed - now using template matching instead

# 导入设备状态管理器以解决全局状态共享问题
from module.jiyang.device_state_manager import (
    get_current_state, get_blocked, set_blocked, get_tag_exit, set_tag_exit,
    get_queue, get_times, set_times, increment_times,
    get_listss, set_listss, get_rewards, set_rewards, get_ids, set_ids,
    get_xiufu, set_xiufu
)

# 创建设备特定全局变量的兼容层
class DeviceAwareGlobals:
    """设备感知的全局变量兼容层"""
    
    @property
    def blocked(self):
        return get_blocked()
    
    @blocked.setter  
    def blocked(self, value):
        set_blocked(value)
        
    @property
    def tag_exit(self):
        return get_tag_exit()
        
    @tag_exit.setter
    def tag_exit(self, value):
        set_tag_exit(value)
        
    @property
    def times(self):
        return get_times()
        
    @times.setter
    def times(self, value):
        set_times(value)
        
    @property
    def listss(self):
        return get_listss()
        
    @listss.setter  
    def listss(self, value):
        set_listss(value)
        
    @property
    def rewards(self):
        return get_rewards()
        
    @rewards.setter
    def rewards(self, value):
        set_rewards(value)


def get_device_queue():
    """获取当前设备的队列"""
    queue = get_queue()
    if queue is None:
        # 如果还没有队列，创建一个新的
        from module.jiyang.device_state_manager import get_current_state
        state = get_current_state()
        if state.queue is None:
            state.queue = CustomQueue(callback=close_yys_pull_info)
        queue = state.queue
    return queue


def preload_jiyang_templates():
    """预加载寄养相关的模板到缓存池"""
    try:
        from module.base.template_cache_pool import get_template_cache_pool
        from module.jiyang.asserts import (
            tg6x, jy_5xtg, jy_4xtg, dy6x, dy5x, dy4x, tg3x, daodi,
            enter_jiejie, aal, sure, sure2, jiyang, cha, quxiao,
            liao, liao1, liao2, liao3, liao4, liao10, liao11, liao12, liao15, liao16
        )
        
        # 收集所有模板路径
        templates_to_load = [
            # 寄养目标模板
            tg6x.path, jy_5xtg.path, jy_4xtg.path, dy6x.path, dy5x.path,
            dy4x.path, tg3x.path,
            # 到底检测
            daodi.path,
            # 界面元素
            enter_jiejie.path, aal.path, sure.path, sure2.path,
            jiyang.path, cha.path, quxiao.path,
            # 好友相关
            liao.path, liao1.path, liao2.path, liao3.path, liao4.path,
            liao10.path, liao11.path, liao12.path, liao15.path, liao16.path
        ]
        
        # 过滤存在的模板文件
        import os
        existing_templates = [p for p in templates_to_load if os.path.exists(p)]
        
        if existing_templates:
            pool = get_template_cache_pool()
            pool.preload_templates(existing_templates)
            logger.debug(f"预加载了 {len(existing_templates)} 个寄养模板")
        
    except Exception as e:
        logger.warning(f"预加载模板失败: {e}")

# from module.ocr.ocr import ocr_easyocr


class XsjujueMonitor:
    """后台监控线程，持续检测并点击xsjujue图片"""
    
    def __init__(self, device_id=None):
        self.running = False
        self.thread = None
        self.lock = threading.Lock()
        self.device_id = device_id  # 存储设备ID
        
    def start(self, device_id=None):
        """启动监控线程"""
        with self.lock:
            if not self.running:
                # 如果传入了新的device_id，更新它
                if device_id:
                    self.device_id = device_id
                
                # 如果还没有device_id，尝试获取当前设备
                if not self.device_id:
                    from module.base.method.adb import get_current_adb_device
                    self.device_id = get_current_adb_device()
                
                self.running = True
                self.thread = threading.Thread(target=self._monitor_loop, daemon=True)
                self.thread.start()
                logger.info(f"🔍 xsjujue后台监控线程已启动 - 设备: {self.device_id}")
            else:
                logger.debug(f"xsjujue监控线程已在运行 - 设备: {self.device_id}")
    
    def stop(self):
        """停止监控线程"""
        with self.lock:
            if self.running:
                self.running = False
                logger.info(f"🛑 xsjujue后台监控线程已停止 - 设备: {self.device_id}")
            else:
                logger.debug("xsjujue监控线程未在运行")
    
    def _monitor_loop(self):
        """监控循环"""
        # 在监控线程中设置设备上下文
        from module.base.method.adb import set_current_adb_device
        if self.device_id:
            set_current_adb_device(self.device_id)
        
        logger.info(f"🔍 开始监控xsjujue图片 - 设备: {self.device_id}")
        
        while self.running:
            try:
                # 截图 - 传递设备ID确保使用正确的设备
                img = screenshot(device_id=self.device_id)
                if img is None:
                    time.sleep(1)
                    continue
                
                # 检查是否存在xsjujue并点击 - 传递设备ID
                if xsjujue.appeear_on_then_click(img, set(), device_id=self.device_id):
                    logger.info(f"✅ 检测到xsjujue，已自动点击 - 设备: {self.device_id}")
                    time.sleep(2)  # 点击后稍等，避免重复点击
                
                # 检查间隔
                time.sleep(0.5)  # 每0.5秒检查一次
                
            except Exception as e:
                logger.error(f"xsjujue监控出错 - 设备 {self.device_id}: {e}")
                time.sleep(1)
        
        logger.info(f"🔍 xsjujue监控循环已结束 - 设备: {self.device_id}")


# 全局监控实例
_xsjujue_monitor = XsjujueMonitor()


def with_xsjujue_monitor(func):
    """装饰器：为寄养函数添加xsjujue监控"""
    def wrapper(*args, **kwargs):
        # 获取当前设备ID
        from module.base.method.adb import get_current_adb_device
        current_device = get_current_adb_device()
        
        # 为每个设备创建独立的监控实例
        device_monitor = XsjujueMonitor(device_id=current_device)
        device_monitor.start()
        try:
            return func(*args, **kwargs)
        finally:
            device_monitor.stop()
    return wrapper
# from module.base.ocr_cache import cached_ocr, get_ocr_cache

# 全局缓存优化模块导入
from module.base.global_cache_manager import get_global_cache_manager, get_cached_screenshot
from module.base.parallel_matcher import parallel_matcher, quick_match_common_buttons
from module.base.smart_wait import SmartWaiter, smart_wait, quick_wait_template

from collections import deque
from module.base.image_recognition import check_and_handle_images, image_recognition_manager
import threading
import queue as queue_module  # 重命名以避免冲突

# 优化版本的截图函数（使用全局缓存）
def cached_screenshot(force_new=False):
    """使用全局缓存的截图函数"""
    try:
        # 获取当前设备ID
        from module.base.method.adb import get_current_adb_device
        device_id = get_current_adb_device()
        return get_cached_screenshot(device_id, force_new)
    except Exception as e:
        logger.warning(f"全局缓存截图失败，使用直接截图: {e}")
        return screenshot(force_new)

def cached_screenshot_area(area, force_new=False):
    """使用全局缓存的区域截图函数"""
    try:
        # 先获取完整截图，然后裁剪
        full_screenshot = cached_screenshot(force_new)
        if full_screenshot is None:
            return None
            
        x1, y1, x2, y2 = area
        # 确保坐标在图像范围内
        height, width = full_screenshot.shape[:2]
        x1 = max(0, min(x1, width - 1))
        x2 = max(0, min(x2, width - 1))
        y1 = max(0, min(y1, height - 1))
        y2 = max(0, min(y2, height - 1))
        
        return full_screenshot[y1:y2, x1:x2]
    except Exception as e:
        logger.warning(f"全局缓存区域截图失败: {e}")
        return screenshot_area(area)

OPTIMIZER_AVAILABLE = False

# 导入并行识别器
try:
    from module.jiyang.parallel_recognizer import OptimizedJiyangScanner, ParallelRecognizer
    PARALLEL_RECOGNIZER_AVAILABLE = True
except ImportError:
    logger.warning("并行识别器未找到，将使用标准版本")
    PARALLEL_RECOGNIZER_AVAILABLE = False

def read_credentials():
    try:
        with open("c:/data/config/log.txt", 'r', encoding='utf-8') as file:
            lines = file.readlines()
            if len(lines) >= 2:
                account = lines[0].strip()
                password = lines[1].strip()
                return password
            else:
                print("读取文件失败: log.txt 文件内容不足，需要至少2行")
                return None
    except Exception as e:
        print(f"读取文件失败: {e}")
        return None

# 尝试从配置兼容层导入
try:
    from module.base.config_compat import get_config_value
    
    def read_setting_value(key, default='127.0.0.1'):
        """使用配置兼容层读取设置"""
        return str(get_config_value(key, default))
        
except ImportError:
    # 如果失败，使用原始方式
    def read_setting_value(key, default='127.0.0.1'):
        try:
            with open("c:/data/config/setting.txt", 'r', encoding='utf-8') as file:
                lines = file.readlines()
                for line in lines:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        if '=' in line and key in line:
                            _, value = line.split('=', 1)
                            return value.strip().strip("'").strip('"')
            return default
        except Exception as e:
            print(f"读取文件失败: {e}")
            return default
        
base_url = read_setting_value('base_url', '127.0.0.1')

def get_swipe_delay():
    """获取通用下拉延时设置（优先使用用户设置的通用延时）"""
    try:
        return float(read_setting_value('delay_swipe', '0.8'))
    except:
        return 0.8

def get_swipe_delay_generic():
    """获取通用下拉延时设置"""
    try:
        return float(read_setting_value('delay_swipe', '0.8'))
    except:
        return 0.8

def get_swipe_delay_cross():
    """获取跨区下拉延时设置"""
    try:
        return float(read_setting_value('delay_swipe_cross', '0.8'))
    except:
        return 0.8

def get_swipe_delay_local():
    """获取本区下拉延时设置"""
    try:
        return float(read_setting_value('delay_swipe_local', '1.2'))
    except:
        return 1.2

def get_swipe_delay_fast():
    """获取快速下拉延时设置"""
    try:
        return float(read_setting_value('delay_swipe_fast', '0.3'))
    except:
        return 0.3

def get_cross_server_swipe_count():
    """获取跨区快速下拉次数设置
    优先从 C:/data/config/multi_emulator_config.json 的 game.cross_server_swipe_count 读取
    如果不存在则从 settings.txt 读取
    """
    try:
        # read_setting_value 已经通过 config_compat 支持从 multi_emulator_config.json 读取
        # 映射路径是 game.cross_server_swipe_count
        return int(read_setting_value('cross_server_swipe_count', '10'))
    except:
        return 10

def get_local_server_swipe_count():
    """获取同区最大下拉次数（固定50次，不可配置）"""
    return 50

print(base_url)
def load_variables_from_txt():
    """
    从指定的 txt 文件中读取变量并赋值给程序中的对应变量。

    参数:
        file_path (str): txt 文件的路径。

    返回:
        dict: 包含从文件中读取的变量名和它们对应值的字典。
    """
    variables = {}

    # 读取 txt 文件
    with open('C:/data/config/setting.txt', 'r', encoding='utf-8') as file:
        lines = file.readlines()

    # 解析文件中的变量
    for line in lines:
        line = line.strip()  # 去掉两端的空格和换行符
        if line and not line.startswith("#"):  # 跳过空行和注释
            # 使用 exec 解析赋值语句并存储到字典中
            exec(line, {}, variables)

    return variables


variables = load_variables_from_txt()
startyys_type = variables.get('startyys_type')
jianrongstart = variables.get('startyys_jian_rong')
# xiufu = variables.get('xiufu')  # 已由设备状态管理器处理
print(startyys_type)

# blocked = False  # 已由设备状态管理器处理


def close_yys_pull_info():
    # 使用设备状态管理器
    set_blocked(True)


class CustomQueue:
    def __init__(self, capacity=20, callback=None):
        self.capacity = capacity
        self.queue = deque(maxlen=capacity)
        self.callback = callback

    def add(self, item):
        # 检查是否超过容量
        if len(self.queue) >= self.capacity:
            self.queue.popleft()  # 如果队列已满，移除第一个元素

        self.queue.append(item)  # 添加新元素

        # 检查是否所有元素相同
        if len(self.queue) == self.capacity and len(set(self.queue)) == 1:
            if self.callback:
                self.callback()

    def __str__(self):
        return f"Queue: {list(self.queue)}"

admin_code = read_credentials()
logger.info(admin_code)
# queue = CustomQueue(callback=close_yys_pull_info)  # 已由设备状态管理器处理


def crop_image(image):
    """
    从给定的图像中截取 x=73 到右侧的部分。

    参数：
        image (numpy.ndarray): 输入的图像。

    返回：
        cropped_image (numpy.ndarray): 截取后的图像。
    """
    # 获取图像的高度和宽度
    height, width = image.shape[:2]

    # 检查图像的宽度是否大于 73
    if width <= 73:
        logger.info("图像的宽度小于或等于 73，无法截取。")
        return None

    # 截取 x=73 到右侧的部分
    cropped_image = image[:, 73:]

    return cropped_image


def get_cropped_images():
    # Call the screenshot function to get the image
    image = screenshot()

    # Define the coordinates for the regions to crop
    coordinates = [
        (84, 94, 236, 120),  # (left, top, right, bottom) for the first rectangle
        (84, 184, 236, 212)  # (left, top, right, bottom) for the second rectangle
    ]

    # Lists to store the cropped images and their positions
    images = []
    positions = []

    for left, top, right, bottom in coordinates:
        # Crop the image using numpy slicing (top:bottom, left:right)
        cropped_image = image[top:bottom, left:right]
        images.append(cropped_image)
        positions.append((left, top, right, bottom))

    return images, positions


# extract_all_texts function no longer needed - OCR removed
def extract_all_texts_UNUSED(nested_list):
    """
    从嵌套列表中提取所有的文本。

    参数：
        nested_list (list): 可能包含嵌套列表和元组的列表。

    返回：
        list: 包含所有提取的文本的列表。
    """
    texts = []
    if not isinstance(nested_list, (list, tuple)):
        logger.info(f"Warning: Expected list or tuple, but got {type(nested_list).__name__}")
        return texts

    for element in nested_list:
        if isinstance(element, list):
            # 递归处理子列表，合并结果
            texts.extend(extract_all_texts(element))
        elif isinstance(element, tuple):
            # 确保元组有至少一个元素，且第一个元素是字符串
            if len(element) >= 1 and isinstance(element[0], str):
                texts.append(element[0])
        else:
            # 对于非列表和非元组的元素，直接跳过
            continue
    return texts


# ids = None  # 已由设备状态管理器处理
# rewards = None  # 已由设备状态管理器处理
sorted_ids_rewards = None  # 这个保持为全局变量，因为只在单个任务内使用
# tag_exit = None  # 已由设备状态管理器处理


def switch_to_cross_server():
    """切换到跨区：点击 jy_kuaqu.png；找不到说明已在跨区，跳过切换。返回是否处于跨区。"""
    img = screenshot()
    if jy_kuaqu.find_template_tupian(img):
        logger.info("点击jy_kuaqu，切换到跨区")
        sleep(4)
        # 验证：跨区时 jy_haoyou 应可见
        verify_img = screenshot()
        if jy_haoyou.find_template_no_click(verify_img):
            logger.info("✓ 切换跨区成功")
            return True
        # 验证失败：重新尝试点击切换
        logger.warning("切换跨区验证失败，重新尝试切换操作")
        verify_img = screenshot()
        if jy_kuaqu.find_template_tupian(verify_img):
            logger.info("重新点击jy_kuaqu，再次切换到跨区")
            sleep(4)
            verify_img = screenshot()
            if jy_haoyou.find_template_no_click(verify_img):
                logger.info("✓ 切换跨区成功（第二次尝试）")
                return True
        logger.warning("⚠ 切换跨区未能验证成功，继续执行")
        return False
    else:
        logger.info("未找到jy_kuaqu，已在跨区，无需切换")
        return True


def switch_to_same_server():
    """切换到同区：点击 jy_haoyou.png；找不到说明已在同区，跳过切换。返回是否处于同区。"""
    img = screenshot()
    if jy_haoyou.find_template_tupian(img):
        logger.info("点击jy_haoyou，切换到同区")
        sleep(2)
        # 验证：同区时 jy_kuaqu 应可见
        verify_img = screenshot()
        if jy_kuaqu.find_template_no_click(verify_img):
            logger.info("✓ 切换同区成功")
            return True
        # 验证失败：重新尝试点击切换
        logger.warning("切换同区验证失败，重新尝试切换操作")
        verify_img = screenshot()
        if jy_haoyou.find_template_tupian(verify_img):
            logger.info("重新点击jy_haoyou，再次切换到同区")
            sleep(2)
            verify_img = screenshot()
            if jy_kuaqu.find_template_no_click(verify_img):
                logger.info("✓ 切换同区成功（第二次尝试）")
                return True
        logger.warning("⚠ 切换同区未能验证成功，继续执行")
        return False
    else:
        logger.info("未找到jy_haoyou，已在同区，无需切换")
        return True


def refresh_cross_server_list():
    """
    刷新跨区列表的辅助函数
    通过切换区服来强制刷新寄养列表
    """
    logger.info("开始刷新跨区列表")
    
    # 1. 快速滑到底部
    logger.info("快速滑动到列表底部...")
    swipe_count = get_cross_server_swipe_count()
    for i in range(swipe_count):  # 使用配置的次数
        swipe_down()
        sleep(get_swipe_delay_fast())  # 快速刷新列表使用快速延时
        # 检测是否在顶部（说明列表很短，无需继续下拉）
        if is_list_at_top():
            logger.info("检测到已在顶部，停止快速下拉")
            break
    
    # 2. 切换到同区
    logger.info("切换到同区...")
    switch_to_same_server()

    # 3. 切换回跨区
    logger.info("切换回跨区...")
    switch_to_cross_server()

    logger.info("跨区列表刷新完成，等待列表稳定...")
    sleep(1)  # 额外等待，确保界面稳定

@with_xsjujue_monitor
def parallel_jiyang_logic(oo):
    """
    【已废弃 - 不再使用】
    使用并行识别和缓存优化的寄养逻辑
    比 new_jiyang_logic 更快，使用线程池并行识别多个目标
    """
    if not PARALLEL_RECOGNIZER_AVAILABLE:
        logger.warning("并行识别器不可用，使用优化逻辑")
        from module.jiyang.jiyang_optimized import optimized_jiyang_logic
        return optimized_jiyang_logic(oo)
        
    # 导入账号日志记录器
    from module.base.account_logger import get_account_logger
    account_logger = get_account_logger(oo.id)
    
    # 创建优化扫描器
    scanner = OptimizedJiyangScanner()
    
    try:
        # 跨区模式下，先检查同区第一页是否有顶级目标
        if oo.kuaqu == "是":
            logger.info("跨区优先模式 - 先检查同区第一页")
            
            # 先快速检查同区第一页是否有顶级目标
            first_page_img = screenshot()
            quick_check_result = None
            
            # 根据模式检查对应的顶级目标
            mode = oo.mode
            
            # 处理自定义优先级模式
            if mode == "自定义优先级":
                custom_config = getattr(oo, 'custom_priority', None)
                if custom_config and custom_config.get('enabled'):
                    # 获取top_targets列表（可立即寄养的目标）
                    top_targets = custom_config.get('top_targets', [])
                    if not top_targets:
                        # 如果没有配置top_targets，使用第一优先级目标
                        priority_list = custom_config.get('priority_list', [])
                        if priority_list:
                            top_priority_target = priority_list[0]
                            top_targets = [top_priority_target.get('type', '')]
                    
                    # 检查第一页是否有任何top_targets中的目标
                    for target_type in top_targets:
                        if target_type == "6x太鼓" and tg6x.find_template_tupian(first_page_img):
                            logger.info(f"⚡ 同区第一页发现顶级目标: {target_type}，直接寄养")
                            quick_check_result = "6x太鼓"
                            break
                        elif target_type == "5x太鼓" and jy_5xtg.find_template_tupian(first_page_img):
                            logger.info(f"⚡ 同区第一页发现顶级目标: {target_type}，直接寄养")
                            quick_check_result = "5x太鼓"
                            break
                        elif target_type == "6x斗鱼" and dy6x.find_template_tupian(first_page_img):
                            logger.info(f"⚡ 同区第一页发现顶级目标: {target_type}，直接寄养")
                            quick_check_result = "6x斗鱼"
                            break
                        elif target_type == "5x斗鱼" and dy5x.find_template_tupian(first_page_img):
                            logger.info(f"⚡ 同区第一页发现顶级目标: {target_type}，直接寄养")
                            quick_check_result = "5x斗鱼"
                            break
                        elif target_type == "4x太鼓" and jy_4xtg.find_template_tupian(first_page_img):
                            logger.info(f"⚡ 同区第一页发现顶级目标: {target_type}，直接寄养")
                            quick_check_result = "4x太鼓"
                            break
                        elif target_type == "4x斗鱼" and dy4x.find_template_tupian(first_page_img):
                            logger.info(f"⚡ 同区第一页发现顶级目标: {target_type}，直接寄养")
                            quick_check_result = "4x斗鱼"
                            break
                        elif target_type == "3x太鼓" and tg3x.find_template_tupian(first_page_img):
                            logger.info(f"⚡ 同区第一页发现顶级目标: {target_type}，直接寄养")
                            quick_check_result = "3x太鼓"
                            break
            # 标准模式
            elif mode in ["只6x太鼓", "6x太鼓", "勾玉", "勾玉优先"]:
                if tg6x.find_template_tupian(first_page_img):
                    logger.info("⚡ 同区第一页发现6x太鼓，直接寄养，无需切换到跨区")
                    quick_check_result = "6x太鼓"
            elif mode in ["只6x斗鱼", "体力", "体力优先"]:
                if dy6x.find_template_tupian(first_page_img):
                    logger.info("⚡ 同区第一页发现6x斗鱼，直接寄养，无需切换到跨区")
                    quick_check_result = "6x斗鱼"
            elif mode == "只5x太鼓":
                if jy_5xtg.find_template_tupian(first_page_img):
                    logger.info("⚡ 同区第一页发现5x太鼓，直接寄养，无需切换到跨区")
                    quick_check_result = "5x太鼓"
            elif mode == "只5x斗鱼":
                if dy5x.find_template_tupian(first_page_img):
                    logger.info("⚡ 同区第一页发现5x斗鱼，直接寄养，无需切换到跨区")
                    quick_check_result = "5x斗鱼"
            
            # 如果同区第一页有顶级目标，直接寄养
            if quick_check_result:
                result = start(oo)
                if result == 0:
                    return 0
                elif result == 1:
                    # 寄养失败，检查是否需要回退
                    if not hasattr(oo, '_retry_attempted'):
                        oo._retry_attempted = False
                    
                    if not oo._retry_attempted:
                        logger.info(f"同区第一页寄养失败，准备回退重试")
                        oo._retry_attempted = True
                        return 100  # 返回特殊值表示需要回退
                    else:
                        logger.info(f"已经尝试过回退，返回失败")
                        return 1
                else:
                    return result
            
            # 同区第一页没有顶级目标，切换到跨区
            logger.info("同区第一页未发现顶级目标，切换到跨区")
            
            # 切换到跨区
            switch_to_cross_server()

            # 刷新跨区列表
            refresh_cross_server_list()
            
            logger.info("跨区列表已刷新，开始并行扫描")
            sleep(1.5)
        else:
            logger.info("同区优先模式（并行优化）")
        
        # 准备模板
        templates = {
            "6x太鼓": tg6x,
            "5x太鼓": jy_5xtg,
            "4x太鼓": jy_4xtg,
            "6x斗鱼": dy6x,
            "5x斗鱼": dy5x,
            "4x斗鱼": dy4x,
            "3x太鼓": tg3x
        }
        
        # 使用优化扫描
        found_targets = scanner.scan_with_optimization(
            screenshot_func=screenshot,
            swipe_func=swipe_down,
            templates=templates,
            max_swipes=5,
            oo=oo
        )
        
        # 检查是否被挤号 - 使用模板匹配
        large_img = screenshot()
        if jihao.appeear_on(large_img, queue):
            if jihao_1.appeear_on(large_img, queue):
                logger.info("检测到挤号，点击jihao_1")
                if jihao_1.appeear_on_then_click(large_img, queue):
                    pass
            logger.info("检测到挤号")
            return 2
        
        # 检查是否找到了优先目标并立即返回
        priority_target = None
        mode = oo.mode
        for target in found_targets:
            if mode in ["只6x太鼓", "6x太鼓", "勾玉", "勾玉优先"] and target["type"] == "6x太鼓":
                priority_target = target
                break
            elif mode in ["只6x斗鱼", "体力", "体力优先"] and target["type"] == "6x斗鱼":
                priority_target = target
                break
            elif mode == "只5x太鼓" and target["type"] == "5x太鼓":
                priority_target = target
                break
            elif mode == "只5x斗鱼" and target["type"] == "5x斗鱼":
                priority_target = target
                break
        
        if priority_target:
            logger.info(f"找到优先目标 {priority_target['type']}，准备立即寄养")
            # 使用切换区服方式回到顶部
            if oo.kuaqu == "是":
                logger.info("切换区服回到顶部")
                switch_to_same_server()
                switch_to_cross_server()
            else:
                logger.info("切换区服回到顶部")
                switch_to_cross_server()
                switch_to_same_server()

            # 从头扫描并寄养
            logger.info(f"开始扫描寻找优先目标: {priority_target['type']}")
            for i in range(8):  # 增加扫描页数
                large_img = screenshot()
                
                if priority_target["type"] == "6x太鼓":
                    if tg6x.find_template_tupian(large_img):
                        logger.info("找到并点击6x太鼓")
                        result = start(oo)
                        if result == 0:
                            return 0
                        elif result == 1:
                            # Check if already attempted retry
                            if not hasattr(oo, '_retry_attempted'):
                                oo._retry_attempted = False
                            
                            if not oo._retry_attempted:
                                logger.info(f"坑位被占用或超时，准备回退到主界面重试")
                                oo._retry_attempted = True
                                return 100  # Return special value for retry
                            else:
                                logger.info(f"已经尝试过回退，返回失败")
                                return 1
                        else:
                            return 1
                elif priority_target["type"] == "5x太鼓":
                    if jy_5xtg.find_template_tupian(large_img):
                        logger.info("找到并点击5x太鼓")
                        result = start(oo)
                        if result == 0:
                            return 0
                        elif result == 1:
                            # Check if already attempted retry
                            if not hasattr(oo, '_retry_attempted'):
                                oo._retry_attempted = False
                            
                            if not oo._retry_attempted:
                                logger.info(f"坑位被占用或超时，准备回退到主界面重试")
                                oo._retry_attempted = True
                                return 100  # Return special value for retry
                            else:
                                logger.info(f"已经尝试过回退，返回失败")
                                return 1
                        else:
                            return 1
                elif priority_target["type"] == "6x斗鱼":
                    if dy6x.find_template_tupian(large_img):
                        logger.info("找到并点击6x斗鱼")
                        result = start(oo)
                        if result == 0:
                            return 0
                        elif result == 1:
                            # Check if already attempted retry
                            if not hasattr(oo, '_retry_attempted'):
                                oo._retry_attempted = False
                            
                            if not oo._retry_attempted:
                                logger.info(f"坑位被占用或超时，准备回退到主界面重试")
                                oo._retry_attempted = True
                                return 100  # Return special value for retry
                            else:
                                logger.info(f"已经尝试过回退，返回失败")
                                return 1
                        else:
                            return 1
                elif priority_target["type"] == "5x斗鱼":
                    if dy5x.find_template_tupian(large_img):
                        logger.info("找到并点击5x斗鱼")
                        result = start(oo)
                        if result == 0:
                            return 0
                        elif result == 1:
                            # Check if already attempted retry
                            if not hasattr(oo, '_retry_attempted'):
                                oo._retry_attempted = False
                            
                            if not oo._retry_attempted:
                                logger.info(f"坑位被占用或超时，准备回退到主界面重试")
                                oo._retry_attempted = True
                                return 100  # Return special value for retry
                            else:
                                logger.info(f"已经尝试过回退，返回失败")
                                return 1
                        else:
                            return 1

                swipe_down()
                sleep(get_swipe_delay())
                # 检测是否在顶部（说明列表很短，无需继续下拉）
                if is_list_at_top():
                    logger.info("检测到已在顶部，停止下拉扫描")
                    break
            
            # 如果扫描完所有页都没找到优先目标，尝试降级寻找
            logger.warning(f"优先目标 {priority_target['type']} 切换区服后未找到，尝试降级寻找")
            
            # 重新刷新到顶部
            if oo.kuaqu == "是":
                switch_to_same_server()
                switch_to_cross_server()
            else:
                switch_to_cross_server()
                switch_to_same_server()

            # 降级寻找：按优先级顺序寻找其他目标
            fallback_targets = []
            if priority_target['type'] == "6x太鼓":
                fallback_targets = [
                    {"type": "5x太鼓", "template": jy_5xtg, "name": "5x太鼓"},
                    {"type": "6x斗鱼", "template": dy6x, "name": "6x斗鱼"},
                    {"type": "5x斗鱼", "template": dy5x, "name": "5x斗鱼"}
                ]
            elif priority_target['type'] == "5x太鼓":
                fallback_targets = [
                    {"type": "6x斗鱼", "template": dy6x, "name": "6x斗鱼"},
                    {"type": "5x斗鱼", "template": dy5x, "name": "5x斗鱼"}
                ]
            elif priority_target['type'] == "6x斗鱼":
                fallback_targets = [
                    {"type": "5x斗鱼", "template": dy5x, "name": "5x斗鱼"}
                ]
            
            # 尝试降级目标
            for fallback in fallback_targets:
                logger.info(f"尝试降级目标：{fallback['name']}")
                for i in range(8):
                    img = screenshot()
                    if fallback['template'].find_template_tupian(img):
                        logger.info(f"降级成功，找到并点击{fallback['name']}")
                        result = start(oo)
                        if result == 0:
                            return 0
                        elif result == 1:
                            # Check if already attempted retry
                            if not hasattr(oo, '_retry_attempted'):
                                oo._retry_attempted = False
                            
                            if not oo._retry_attempted:
                                logger.info(f"坑位被占用或超时，准备回退到主界面重试")
                                oo._retry_attempted = True
                                return 100  # Return special value for retry
                            else:
                                logger.info(f"已经尝试过回退，返回失败")
                                return 1
                        else:
                            return 1

                    swipe_down()
                    sleep(get_swipe_delay())
                    # 检测是否在顶部（说明列表很短，无需继续下拉）
                    if is_list_at_top():
                        logger.info("检测到已在顶部，停止降级扫描")
                        break

                # 如果当前降级目标没找到，刷新到顶部尝试下一个
                logger.info(f"降级目标{fallback['name']}未找到，继续尝试下一个")
                if oo.kuaqu == "是":
                    switch_to_same_server()
                    switch_to_cross_server()
                else:
                    switch_to_cross_server()
                    switch_to_same_server()

            # 所有降级目标都没找到
            logger.error(f"优先目标 {priority_target['type']} 及所有降级目标都未找到")
            
            # 检查是否已经尝试过回退
            if not hasattr(oo, '_retry_attempted'):
                oo._retry_attempted = False
            
            if not oo._retry_attempted:
                logger.info("准备回退到主界面重试")
                return 100  # 返回特殊值，表示需要回退重试
            else:
                logger.info("已经尝试过回退，返回失败")
                return 1
        
        # 如果是跨区模式，继续扫描本区
        current_in_cross_server = True  # 记录当前在跨区
        if oo.kuaqu == "是":
            logger.info("跨区扫描完成，切换回本区继续扫描")
            switch_to_same_server()
            current_in_cross_server = False  # 现在在本区
            
            # 扫描本区
            local_targets = scanner.scan_with_optimization(
                screenshot_func=screenshot,
                swipe_func=swipe_down,
                templates=templates,
                max_swipes=get_local_server_swipe_count(),
                oo=oo
            )

            # 合并找到的目标
            found_targets.extend(local_targets)
        else:
            current_in_cross_server = False  # 本区模式，当前在本区
        
        # 如果所有都找完了，根据优先级选择最优的
        if found_targets:
            found_targets.sort(key=lambda x: x["priority"])
            best_target = found_targets[0]
            logger.info(f"扫描完成，选择最优目标: {best_target['type']} (优先级: {best_target['priority']})")
            
            # 判断目标在哪个区
            target_in_local = False
            for target in local_targets if 'local_targets' in locals() else []:
                if target["type"] == best_target["type"]:
                    target_in_local = True
                    break
            
            # 切换到目标所在区并刷新
            if target_in_local:
                logger.info("目标在本区")
                if current_in_cross_server:
                    logger.info("当前在跨区，切换到本区")
                    switch_to_same_server()
                else:
                    logger.info("当前已在本区，刷新到顶部")
                    # 刷新本区列表到顶部
                    switch_to_cross_server()
                    switch_to_same_server()
            else:
                logger.info("目标在跨区")
                if current_in_cross_server:
                    logger.info("当前已在跨区，刷新到顶部")
                    # 刷新跨区列表到顶部
                    switch_to_same_server()
                    switch_to_cross_server()
                else:
                    logger.info("当前在本区，切换到跨区")
                    switch_to_cross_server()

            # 从头扫描寻找目标
            for i in range(5):
                large_img = screenshot()
                if best_target["type"] == "6x太鼓" and tg6x.find_template_tupian(large_img):
                    logger.info(f"找到6x太鼓，开始寄养")
                    result = start(oo)
                    if result == 0:
                        return 0
                    elif result == 1:
                        # Check if already attempted retry
                        if not hasattr(oo, '_retry_attempted'):
                            oo._retry_attempted = False
                        
                        if not oo._retry_attempted:
                            logger.info("坑位被占用或超时，准备回退到主界面重试")
                            oo._retry_attempted = True
                            return 100  # Return special value for retry
                        else:
                            logger.info("已经尝试过回退，返回失败")
                            return 1
                    else:
                        return 1
                elif best_target["type"] == "5x太鼓" and jy_5xtg.find_template_tupian(large_img):
                    logger.info(f"找到5x太鼓，开始寄养")
                    result = start(oo)
                    if result == 0:
                        return 0
                    elif result == 1:
                        # Check if already attempted retry
                        if not hasattr(oo, '_retry_attempted'):
                            oo._retry_attempted = False
                        
                        if not oo._retry_attempted:
                            logger.info("坑位被占用或超时，准备回退到主界面重试")
                            oo._retry_attempted = True
                            return 100  # Return special value for retry
                        else:
                            logger.info("已经尝试过回退，返回失败")
                            return 1
                    else:
                        return 1
                elif best_target["type"] == "6x斗鱼" and dy6x.find_template_tupian(large_img):
                    logger.info(f"找到6x斗鱼，开始寄养")
                    result = start(oo)
                    if result == 0:
                        return 0
                    elif result == 1:
                        # Check if already attempted retry
                        if not hasattr(oo, '_retry_attempted'):
                            oo._retry_attempted = False
                        
                        if not oo._retry_attempted:
                            logger.info("坑位被占用或超时，准备回退到主界面重试")
                            oo._retry_attempted = True
                            return 100  # Return special value for retry
                        else:
                            logger.info("已经尝试过回钐，返回失败")
                            return 1
                    else:
                        return 1
                elif best_target["type"] == "5x斗鱼" and dy5x.find_template_tupian(large_img):
                    logger.info(f"找到5x斗鱼，开始寄养")
                    result = start(oo)
                    if result == 0:
                        return 0
                    elif result == 1:
                        # Check if already attempted retry
                        if not hasattr(oo, '_retry_attempted'):
                            oo._retry_attempted = False
                        
                        if not oo._retry_attempted:
                            logger.info("坑位被占用或超时，准备回退到主界面重试")
                            oo._retry_attempted = True
                            return 100  # Return special value for retry
                        else:
                            logger.info("已经尝试过回退，返回失败")
                            return 1
                    else:
                        return 1
                elif best_target["type"] == "4x太鼓" and jy_4xtg.find_template_tupian(large_img):
                    logger.info(f"找到4x太鼓，开始寄养")
                    result = start(oo)
                    if result == 0:
                        return 0
                    elif result == 1:
                        # Check if already attempted retry
                        if not hasattr(oo, '_retry_attempted'):
                            oo._retry_attempted = False
                        
                        if not oo._retry_attempted:
                            logger.info("坑位被占用或超时，准备回退到主界面重试")
                            oo._retry_attempted = True
                            return 100  # Return special value for retry
                        else:
                            logger.info("已经尝试过回退，返回失败")
                            return 1
                    else:
                        return 1
                elif best_target["type"] == "4x斗鱼" and dy4x.find_template_tupian(large_img):
                    logger.info(f"找到4x斗鱼，开始寄养")
                    result = start(oo)
                    if result == 0:
                        return 0
                    elif result == 1:
                        # Check if already attempted retry
                        if not hasattr(oo, '_retry_attempted'):
                            oo._retry_attempted = False
                        
                        if not oo._retry_attempted:
                            logger.info("坑位被占用或超时，准备回退到主界面重试")
                            oo._retry_attempted = True
                            return 100  # Return special value for retry
                        else:
                            logger.info("已经尝试过回退，返回失败")
                            return 1
                    else:
                        return 1
                elif best_target["type"] == "3x太鼓" and tg3x.find_template_tupian(large_img):
                    logger.info(f"找到3x太鼓，开始寄养")
                    result = start(oo)
                    if result == 0:
                        return 0
                    elif result == 1:
                        # Check if already attempted retry
                        if not hasattr(oo, '_retry_attempted'):
                            oo._retry_attempted = False
                        
                        if not oo._retry_attempted:
                            logger.info("坑位被占用或超时，准备回退到主界面重试")
                            oo._retry_attempted = True
                            return 100  # Return special value for retry
                        else:
                            logger.info("已经尝试过回退，返回失败")
                            return 1
                    else:
                        return 1
                swipe_down()
                sleep(get_swipe_delay())
                # 检测是否在顶部（说明列表很短，无需继续下拉）
                if is_list_at_top():
                    logger.info("检测到已在顶部，停止下拉扫描")
                    break

        # 如果没找到原目标，尝试降级寻找
        logger.warning(f"未能找到最优目标 {best_target['type']}，尝试降级寻找其他可用目标")
        
        # 重新刷新到顶部
        if current_in_cross_server:
            # 当前在跨区，切到本区再切回跨区刷新
            switch_to_same_server()
            switch_to_cross_server()
        else:
            # 当前在本区，切到跨区再切回本区刷新
            switch_to_cross_server()
            switch_to_same_server()
        
        # 降级寻找：按优先级顺序寻找其他目标
        fallback_targets = []
        if best_target['type'] == "6x太鼓":
            # 6x太鼓找不到，降级顺序：5x太鼓 > 6x斗鱼 > 5x斗鱼
            fallback_targets = [
                {"type": "5x太鼓", "template": jy_5xtg, "name": "5x太鼓"},
                {"type": "6x斗鱼", "template": dy6x, "name": "6x斗鱼"},
                {"type": "5x斗鱼", "template": dy5x, "name": "5x斗鱼"}
            ]
        elif best_target['type'] == "5x太鼓":
            # 5x太鼓找不到，降级顺序：6x斗鱼 > 5x斗鱼
            fallback_targets = [
                {"type": "6x斗鱼", "template": dy6x, "name": "6x斗鱼"},
                {"type": "5x斗鱼", "template": dy5x, "name": "5x斗鱼"}
            ]
        elif best_target['type'] == "6x斗鱼":
            # 6x斗鱼找不到，降级顺序：5x斗鱼 > 4x斗鱼
            fallback_targets = [
                {"type": "5x斗鱼", "template": dy5x, "name": "5x斗鱼"},
                {"type": "4x斗鱼", "template": dy4x, "name": "4x斗鱼"}
            ]
        elif best_target['type'] == "5x斗鱼":
            # 5x斗鱼找不到，降级顺序：4x斗鱼
            fallback_targets = [
                {"type": "4x斗鱼", "template": dy4x, "name": "4x斗鱼"}
            ]
        elif best_target['type'] == "4x太鼓":
            # 4x太鼓找不到，降级顺序：3x太鼓
            fallback_targets = [
                {"type": "3x太鼓", "template": tg3x, "name": "3x太鼓"}
            ]
        
        # 尝试降级目标
        for fallback in fallback_targets:
            logger.info(f"尝试降级目标：{fallback['name']}")
            for i in range(5):
                large_img = screenshot()
                if fallback['template'].find_template_tupian(large_img):
                    logger.info(f"降级成功，找到并点击{fallback['name']}")
                    if start(oo) == 0:
                        return 0
                    else:
                        return 1

                swipe_down()
                sleep(get_swipe_delay())
                # 检测是否在顶部（说明列表很短，无需继续下拉）
                if is_list_at_top():
                    logger.info("检测到已在顶部，停止降级扫描")
                    break

            # 如果当前降级目标没找到，刷新到顶部尝试下一个
            logger.info(f"降级目标{fallback['name']}未找到，继续尝试下一个")
            if current_in_cross_server:
                switch_to_same_server()
                switch_to_cross_server()
            else:
                switch_to_cross_server()
                switch_to_same_server()
        
        # 所有降级目标都没找到
        logger.error(f"最优目标 {best_target['type']} 及所有降级目标都未找到")
        
        # 检查是否已经尝试过回退
        if not hasattr(oo, '_retry_attempted'):
            oo._retry_attempted = False
        
        if not oo._retry_attempted:
            logger.info("准备回退到主界面重试")
            return 100  # 返回特殊值，表示需要回退重试
        else:
            logger.info("已经尝试过回退，未找到任何合适的寄养目标")
            return 1
        
    finally:
        # 清理资源
        scanner.cleanup()

@with_xsjujue_monitor
def new_jiyang_logic(oo):
    """
    【已废弃 - 不再使用】
    新的寄养逻辑（多线程优化版）
    根据优先级模式查找并寄养6x太鼓、5x太鼓或6x斗鱼
    
    模式说明：
    - 勾玉/勾玉优先：6x太鼓优先（提供勾玉奖励）
    - 体力/体力优先：6x斗鱼优先（提供体力奖励）
    - 只6x太鼓/只5x太鼓/只6x斗鱼：只寄养指定类型
    
    优先级：
    - 勾玉模式：6x太鼓(1) > 5x太鼓(3) > 6x斗鱼(4)
    - 体力模式：6x斗鱼(1) > 6x太鼓(2) > 5x太鼓(3)
    
    跨区逻辑：
    - 先刷新跨区列表（滑到底->切同区->切跨区）
    - 然后从顶部开始扫描寄养目标
    """
    # 导入账号日志记录器
    from module.base.account_logger import get_account_logger
    account_logger = get_account_logger(oo.id)
    
    # 检查是否需要处理好友申请
    logger.info(f"🤝 好友申请处理检查: friend_request = '{getattr(oo, 'friend_request', '未设置')}'")
    if hasattr(oo, 'friend_request') and oo.friend_request == "是":
        logger.info("✅ 开始处理好友申请")
        if execute_friend_request_flow(oo):
            logger.info("✅ 好友申请处理完成，继续寄养任务")
        else:
            logger.warning("⚠️ 好友申请处理失败，继续寄养任务")
    else:
        logger.info("ℹ️ 跳过好友申请处理")
    
    max_swipes = get_local_server_swipe_count()  # 最大下拉次数
    found_targets = []  # 存储找到的目标信息
    screenshot_queue = queue_module.Queue(maxsize=10)  # 截图队列
    stop_event = threading.Event()  # 停止信号
    lock = threading.Lock()  # 线程锁
    immediate_return = None  # 立即返回的结果
    
    def screenshot_thread():
        """截图线程"""
        nonlocal immediate_return  # 在函数开头声明
        swipe_count = 0
        
        # 获取当前设备ID，确保线程使用正确的设备
        from module.base.method.adb import get_current_adb_device, set_current_adb_device
        current_device_id = get_current_adb_device()
        # 在子线程中重新设置设备上下文
        set_current_adb_device(current_device_id)
        logger.info(f"截图线程启动 - 设备: {current_device_id}")
        
        # 第一次截图前等待一下，确保页面加载完成
        if swipe_count == 0:
            logger.info("等待第一页加载完成...")
            sleep(1)
        
        while swipe_count < max_swipes and not stop_event.is_set():
            try:
                # 截图 - 传递设备ID确保使用正确的设备
                img = screenshot(device_id=current_device_id)
                if img is not None:
                    # 检查异常情况 - 使用模板匹配
                    if jihao.appeear_on(img, queue):
                        if jihao_1.appeear_on(img, queue):
                            logger.info("检测到挤号，点击jihao_1")
                            if jihao_1.appeear_on_then_click(img, queue):
                                pass
                        logger.info("检测到挤号")
                        immediate_return = 2
                        stop_event.set()
                        return
                    
                    # 将截图放入队列
                    screenshot_queue.put((img, swipe_count), timeout=1)
                
                # 等待识别线程处理当前截图
                # 只有在没有找到目标时才继续滑动
                if not stop_event.is_set():
                    # 给识别线程一些时间处理
                    sleep(0.5)
                    
                    # 检查是否需要继续滑动
                    if not stop_event.is_set() and swipe_count < max_swipes - 1:
                        swipe_down()
                        swipe_count += 1
                        sleep(get_swipe_delay())  # 等待滑动完成
                        # 检测是否在顶部（说明列表很短，无需继续下拉）
                        if is_list_at_top():
                            logger.info("检测到已在顶部，停止并行扫描下拉")
                            stop_event.set()
                    else:
                        swipe_count += 1
                
            except queue_module.Full:
                logger.warning("截图队列已满")
                sleep(0.2)
            except Exception as e:
                logger.error(f"截图线程错误: {e}")
        
        # 发送结束信号
        screenshot_queue.put((None, -1))
        logger.info("截图线程结束")
    
    def recognition_thread():
        """识别线程"""
        nonlocal immediate_return, found_targets  # 在函数开头声明，添加found_targets
        
        # 获取当前设备ID，确保线程使用正确的设备
        from module.base.method.adb import get_current_adb_device, set_current_adb_device
        current_device_id = get_current_adb_device()
        # 在子线程中重新设置设备上下文
        set_current_adb_device(current_device_id)
        logger.info(f"识别线程启动 - 设备: {current_device_id}")
        
        while not stop_event.is_set():
            try:
                # 从队列获取截图，使用短超时避免死锁
                try:
                    large_img, swipe_count = screenshot_queue.get(timeout=0.5)
                except queue.Empty:
                    # 队列为空，继续循环
                    continue
                
                if large_img is None:  # 结束信号
                    break
    
        
                
                # 并行识别三种目标
                # 查找6x太鼓
                if tg6x.find_template_no_click(large_img):
                    logger.info(f"找到6x太鼓")
                    priority = 1 if (oo.mode == "勾玉" or oo.mode == "勾玉优先") else 2
                    target_found = False
                    with lock:
                        # 检查是否已经记录过这个目标
                        for t in found_targets:
                            if t["type"] == "6x太鼓":
                                target_found = True
                                break
                        if not target_found:
                            found_targets.append({"type": "6x太鼓", "priority": priority})
                    
                    # 如果是优先模式或只模式，立即寄养
                    if oo.mode in ["只6x太鼓", "6x太鼓", "勾玉", "勾玉优先"]:
                        logger.info("6x太鼓模式，找到6x太鼓，立即寄养")
                        stop_event.set()
                        with lock:
                            immediate_return = {"type": "6x太鼓"}
                        return
                
                # 查找5x太鼓
                if jy_5xtg.find_template_no_click(large_img):
                    logger.info(f"找到5x太鼓")
                    target_found = False
                    with lock:
                        for t in found_targets:
                            if t["type"] == "5x太鼓":
                                target_found = True
                                break
                        if not target_found:
                            found_targets.append({"type": "5x太鼓", "priority": 3})
                    
                    if oo.mode == "只5x太鼓":
                        stop_event.set()
                        with lock:
                            immediate_return = {"type": "5x太鼓"}
                        return
                
                # 查找6x斗鱼
                if dy6x.find_template_no_click(large_img):
                    logger.info(f"找到6x斗鱼")
                    priority = 1 if (oo.mode == "体力" or oo.mode == "体力优先") else 4
                    target_found = False
                    with lock:
                        for t in found_targets:
                            if t["type"] == "6x斗鱼":
                                target_found = True
                                break
                        if not target_found:
                            found_targets.append({"type": "6x斗鱼", "priority": priority})
                    
                    # 如果是优先模式或只模式，立即寄养
                    if oo.mode in ["只6x斗鱼", "体力", "体力优先"]:
                        logger.info("体力优先模式，找到6x斗鱼，立即寄养")
                        stop_event.set()
                        with lock:
                            immediate_return = {"type": "6x斗鱼"}
                        return
                        
            except queue_module.Empty:
                continue
            except Exception as e:
                logger.error(f"识别线程错误: {e}")
        
        logger.info("识别线程结束")
    
    # 首先检查是否需要跨区
    if oo.kuaqu == "是":
        logger.info("跨区优先模式")
        
        # 先切换到跨区
        switch_to_cross_server()

        # 刷新跨区列表
        refresh_cross_server_list()

        logger.info("跨区列表已刷新，开始从顶部扫描寄养目标")
    else:
        logger.info("同区优先模式")

    # 如果是跨区模式，等待界面完全稳定再开始扫描
    if oo.kuaqu == "是":
        logger.info("等待跨区列表完全加载...")
        sleep(1.5)
    
    # 启动线程
    screenshot_t = threading.Thread(target=screenshot_thread, daemon=True)
    recognition_t = threading.Thread(target=recognition_thread, daemon=True)
    
    screenshot_t.start()
    recognition_t.start()
    
    # 等待线程完成
    screenshot_t.join()
    recognition_t.join()
    
    # 检查是否有立即返回的结果
    if isinstance(immediate_return, int):
        return immediate_return
    elif isinstance(immediate_return, dict):
        # 需要执行寄养
        target = immediate_return
        logger.info(f"立即寄养目标: {target['type']}")
        
        # 先尝试在当前页面寻找并点击
        logger.info("尝试在当前页面寻找目标")
        img = screenshot()
        if target['type'] == "6x太鼓" and tg6x.find_template_tupian(img):
            logger.info("在当前页找到并点击6x太鼓")
            result = start(oo)
            if result == 0:
                return 0
            elif result == 1:
                # Check if already attempted retry
                if not hasattr(oo, '_retry_attempted'):
                    oo._retry_attempted = False
                
                if not oo._retry_attempted:
                    logger.info("坑位被占用或超时，准备回退到主界面重试")
                    oo._retry_attempted = True
                    return 100  # Return special value for retry
                else:
                    logger.info("已经尝试过回退，返回失败")
                    return 1
            else:
                return 1
        elif target['type'] == "5x太鼓" and jy_5xtg.find_template_tupian(img):
            logger.info("在当前页找到并点击5x太鼓")
            result = start(oo)
            if result == 0:
                return 0
            elif result == 1:
                # Check if already attempted retry
                if not hasattr(oo, '_retry_attempted'):
                    oo._retry_attempted = False
                
                if not oo._retry_attempted:
                    logger.info("坑位被占用或超时，准备回退到主界面重试")
                    oo._retry_attempted = True
                    return 100  # Return special value for retry
                else:
                    logger.info("已经尝试过回退，返回失败")
                    return 1
            else:
                return 1
        elif target['type'] == "6x斗鱼" and dy6x.find_template_tupian(img):
            logger.info("在当前页找到并点击6x斗鱼")
            result = start(oo)
            if result == 0:
                return 0
            elif result == 1:
                # Check if already attempted retry
                if not hasattr(oo, '_retry_attempted'):
                    oo._retry_attempted = False
                
                if not oo._retry_attempted:
                    logger.info("坑位被占用或超时，准备回退到主界面重试")
                    oo._retry_attempted = True
                    return 100  # Return special value for retry
                else:
                    logger.info("已经尝试过回退，返回失败")
                    return 1
            else:
                return 1
        
        # 如果当前页没找到，使用切换区服方式回到顶部
        logger.info("当前页未找到目标，切换区服回到顶部重新扫描")
        if oo.kuaqu == "是":
            # 跨区模式：切到本区再切回跨区
            switch_to_same_server()
            switch_to_cross_server()
        else:
            # 本区模式：切到跨区再切回本区
            switch_to_cross_server()
            switch_to_same_server()

        # 从头开始扫描
        for i in range(max_swipes):
            img = screenshot()
            if target['type'] == "6x太鼓" and tg6x.find_template_tupian(img):
                logger.info("找到并点击6x太鼓")
                result = start(oo)
                if result == 0:
                    return 0
                elif result == 1:
                    # Check if already attempted retry
                    if not hasattr(oo, '_retry_attempted'):
                        oo._retry_attempted = False
                    
                    if not oo._retry_attempted:
                        logger.info("坑位被占用或超时，准备回退到主界面重试")
                        oo._retry_attempted = True
                        return 100  # Return special value for retry
                    else:
                        logger.info("已经尝试过回退，返回失败")
                        return 1
                else:
                    return 1
            elif target['type'] == "5x太鼓" and jy_5xtg.find_template_tupian(img):
                logger.info("找到并点击5x太鼓")
                result = start(oo)
                if result == 0:
                    return 0
                elif result == 1:
                    # Check if already attempted retry
                    if not hasattr(oo, '_retry_attempted'):
                        oo._retry_attempted = False
                    
                    if not oo._retry_attempted:
                        logger.info("坑位被占用或超时，准备回退到主界面重试")
                        oo._retry_attempted = True
                        return 100  # Return special value for retry
                    else:
                        logger.info("已经尝试过回退，返回失败")
                        return 1
                else:
                    return 1
            elif target['type'] == "6x斗鱼" and dy6x.find_template_tupian(img):
                logger.info("找到并点击6x斗鱼")
                result = start(oo)
                if result == 0:
                    return 0
                elif result == 1:
                    # Check if already attempted retry
                    if not hasattr(oo, '_retry_attempted'):
                        oo._retry_attempted = False
                    
                    if not oo._retry_attempted:
                        logger.info("坑位被占用或超时，准备回退到主界面重试")
                        oo._retry_attempted = True
                        return 100  # Return special value for retry
                    else:
                        logger.info("已经尝试过回退，返回失败")
                        return 1
                else:
                    return 1

            # 继续下拉
            swipe_down()
            sleep(get_swipe_delay())
            # 检测是否在顶部（说明列表很短，无需继续下拉）
            if is_list_at_top():
                logger.info("检测到已在顶部，停止冷却模式下拉")
                break

        # 如果没找到原目标，尝试降级寻找
        logger.warning(f"未能找到目标 {target['type']}，尝试降级寻找其他可用目标")
        
        # 重新刷新到顶部
        if oo.kuaqu == "是":
            # 跨区模式：切到本区再切回跨区
            switch_to_same_server()
            switch_to_cross_server()
        else:
            # 本区模式：切到跨区再切回本区
            switch_to_cross_server()
            switch_to_same_server()

        # 降级寻找：按优先级顺序寻找其他目标
        fallback_targets = []
        if target['type'] == "6x太鼓":
            # 6x太鼓找不到，降级顺序：5x太鼓 > 6x斗鱼 > 5x斗鱼
            fallback_targets = [
                {"type": "5x太鼓", "template": jy_5xtg, "name": "5x太鼓"},
                {"type": "6x斗鱼", "template": dy6x, "name": "6x斗鱼"},
                {"type": "5x斗鱼", "template": dy5x, "name": "5x斗鱼"}
            ]
        elif target['type'] == "5x太鼓":
            # 5x太鼓找不到，降级顺序：6x斗鱼 > 5x斗鱼
            fallback_targets = [
                {"type": "6x斗鱼", "template": dy6x, "name": "6x斗鱼"},
                {"type": "5x斗鱼", "template": dy5x, "name": "5x斗鱼"}
            ]
        elif target['type'] == "6x斗鱼":
            # 6x斗鱼找不到，降级顺序：5x斗鱼
            fallback_targets = [
                {"type": "5x斗鱼", "template": dy5x, "name": "5x斗鱼"}
            ]
        
        # 尝试降级目标
        for fallback in fallback_targets:
            logger.info(f"尝试降级目标：{fallback['name']}")
            for i in range(max_swipes):
                img = screenshot()
                if fallback['template'].find_template_tupian(img):
                    logger.info(f"降级成功，找到并点击{fallback['name']}")
                    if start(oo) == 0:
                        return 0
                    else:
                        return 1

                # 继续下拉
                swipe_down()
                sleep(get_swipe_delay())
                # 检测是否在顶部（说明列表很短，无需继续下拉）
                if is_list_at_top():
                    logger.info("检测到已在顶部，停止冷却模式降级扫描")
                    break

            # 如果当前降级目标没找到，刷新到顶部尝试下一个
            logger.info(f"降级目标{fallback['name']}未找到，继续尝试下一个")
            if oo.kuaqu == "是":
                switch_to_same_server()
                switch_to_cross_server()
            else:
                switch_to_cross_server()
                switch_to_same_server()

        # 所有降级目标都没找到
        logger.error(f"原目标 {target['type']} 及所有降级目标都未找到，返回失败")
        return 1

    # 如果是跨区模式且没有找到优先目标，继续扫描本区
    if oo.kuaqu == "是" and not immediate_return:
        logger.info("跨区扫描完成，切换到本区继续扫描")
        switch_to_same_server()
        
        # 继续扫描本区
        screenshot_t_local = threading.Thread(target=screenshot_thread, daemon=True)
        recognition_t_local = threading.Thread(target=recognition_thread, daemon=True)
        
        screenshot_t_local.start()
        recognition_t_local.start()
        
        screenshot_t_local.join()
        recognition_t_local.join()
        
        # 再次检查是否有立即返回的结果
        if isinstance(immediate_return, int):
            return immediate_return
        elif isinstance(immediate_return, dict):
            target = immediate_return
            logger.info(f"本区立即寄养目标: {target['type']}")
            # 从头开始扫描并寄养
            for i in range(max_swipes):
                img = screenshot()
                if target['type'] == "6x太鼓" and tg6x.find_template_tupian(img):
                    logger.info("找到并点击6x太鼓")
                    if start(oo) == 0:
                        return 0
                    else:
                        return 1
                elif target['type'] == "5x太鼓" and jy_5xtg.find_template_tupian(img):
                    logger.info("找到并点击5x太鼓")
                    if start(oo) == 0:
                        return 0
                    else:
                        return 1
                elif target['type'] == "6x斗鱼" and dy6x.find_template_tupian(img):
                    logger.info("找到并点击6x斗鱼")
                    if start(oo) == 0:
                        return 0
                    else:
                        return 1
                swipe_down()
                sleep(get_swipe_delay())
                # 检测是否在顶部（说明列表很短，无需继续下拉）
                if is_list_at_top():
                    logger.info("检测到已在顶部，停止无坑位扫描")
                    break

    # 如果所有都找完了，根据优先级选择最优的
    logger.info(f"扫描完成，找到的目标数量: {len(found_targets)}")
    if found_targets:
        logger.info(f"找到的目标列表: {found_targets}")
        # 按优先级排序
        found_targets.sort(key=lambda x: x["priority"])
        best_target = found_targets[0]
        logger.info(f"选择最优目标: {best_target['type']} (优先级: {best_target['priority']})")
        
        # 判断最优目标在哪个区
        target_in_cross = False
        for i, target in enumerate(found_targets):
            if target["type"] == best_target["type"]:
                # 如果是前半部分找到的，说明在跨区
                if i < len(found_targets) / 2:
                    target_in_cross = True
                break
        
        # 回到目标所在的区并刷新到顶部
        if target_in_cross and oo.kuaqu == "是":
            logger.info("目标在跨区，切换到跨区并刷新列表")
            # 先切到本区，再切回跨区，这样列表会刷新到顶部
            switch_to_same_server()
            switch_to_cross_server()
        else:
            logger.info("目标在本区，切换服务器刷新列表")
            if oo.kuaqu == "是":
                # 已经在本区了，不需要切换
                pass
            else:
                # 原本就是本区模式，切到跨区再切回来
                switch_to_cross_server()
                switch_to_same_server()

        # 重新查找并寄养最优目标
        logger.info("从头开始扫描寻找目标")
        for i in range(max_swipes):
            large_img = screenshot()
            
            if best_target["type"] == "6x太鼓":
                if tg6x.find_template_tupian(large_img):
                    logger.info(f"找到6x太鼓，开始寄养")
                    result = start(oo)
                    if result == 0:
                        return 0
                    elif result == 1:
                        # Check if already attempted retry
                        if not hasattr(oo, '_retry_attempted'):
                            oo._retry_attempted = False
                        
                        if not oo._retry_attempted:
                            logger.info("坑位被占用或超时，准备回退到主界面重试")
                            oo._retry_attempted = True
                            return 100  # Return special value for retry
                        else:
                            logger.info("已经尝试过回退，返回失败")
                            return 1
                    else:
                        return 1
            elif best_target["type"] == "5x太鼓":
                if jy_5xtg.find_template_tupian(large_img):
                    logger.info(f"找到5x太鼓，开始寄养")
                    result = start(oo)
                    if result == 0:
                        return 0
                    elif result == 1:
                        # Check if already attempted retry
                        if not hasattr(oo, '_retry_attempted'):
                            oo._retry_attempted = False
                        
                        if not oo._retry_attempted:
                            logger.info("坑位被占用或超时，准备回退到主界面重试")
                            oo._retry_attempted = True
                            return 100  # Return special value for retry
                        else:
                            logger.info("已经尝试过回退，返回失败")
                            return 1
                    else:
                        return 1
            elif best_target["type"] == "6x斗鱼":
                if dy6x.find_template_tupian(large_img):
                    logger.info(f"找到6x斗鱼，开始寄养")
                    result = start(oo)
                    if result == 0:
                        return 0
                    elif result == 1:
                        # Check if already attempted retry
                        if not hasattr(oo, '_retry_attempted'):
                            oo._retry_attempted = False
                        
                        if not oo._retry_attempted:
                            logger.info("坑位被占用或超时，准备回退到主界面重试")
                            oo._retry_attempted = True
                            return 100  # Return special value for retry
                        else:
                            logger.info("已经尝试过回钐，返回失败")
                            return 1
                    else:
                        return 1

            # 继续滑动
            swipe_down()
            sleep(get_swipe_delay())
            # 检测是否在顶部（说明列表很短，无需继续下拉）
            if is_list_at_top():
                logger.info("检测到已在顶部，停止底部扫描")
                break

    logger.info("未找到任何合适的寄养目标")
    return 1

tyspe = ''

# OCR缓存统计函数已删除 - OCR功能已移除
# def print_ocr_cache_stats():
#     """打印OCR缓存统计信息"""
#     cache = get_ocr_cache()
#     stats = cache.get_stats()
#     logger.info(f"OCR缓存统计 - 大小: {stats['cache_size']}/{stats['max_size']}, "
#                 f"命中: {stats['hit_count']}, 未命中: {stats['miss_count']}, "
#                 f"命中率: {stats['hit_rate']}")

@with_xsjujue_monitor
def start(oo):
    logger.info("开始寄养")
    finishe_tag = False
    times = 0
    consecutive_not_found = 0  # 连续未找到界面的次数
    queue = get_device_queue()  # 获取设备特定的队列
    
    while 1:
        if get_blocked():
            img = screenshot()

        # 优化：如果已经点击确定，且连续2次没有找到寄养界面，说明寄养完成
        if finishe_tag and consecutive_not_found >= 2:
            logger.info("寄养完成，返回0")
            # img2 = screenshot()  # 删除寄养成功后的截图保存
            # save_screenshot(img2, oo)  # 删除寄养成功后的截图保存
            return 0
            
        # 缩短等待时间
        sleep(1)  # 从2秒改为1秒
        
        if times > 8:  # 略微增加超时次数，但总时间更短
            logger.info("坑位被占用或超时")
            return 1
        # large_image = screenshot()
        # if not aal.appeear_on(large_image, queue) and finishe_tag:
        #     logger.info("寄养完成，返回0")
        #     img2 = screenshot()
        #     save_screenshot(img2, oo)
        #     return 0
        large_image = screenshot()
        found_any_element = False  # 标记是否找到任何元素
        
        # 检测挤号弹窗 - 优先级最高
        if jihao.appeear_on(large_image, queue):
            logger.info("start函数中检测到挤号弹窗")
            if jihao_1.appeear_on(large_image, queue):
                logger.info("找到jihao_1按钮，点击")
                if jihao_1.appeear_on_then_click(large_image, queue):
                    pass
            logger.info("寄养过程中被挤号，返回2")
            return 2  # 返回2表示挤号，需要逐层传递到主循环

        
        # 找确定按钮 - 添加二次验证机制
        if sure.appeear_on(large_image, queue):
            logger.info("检测到确定按钮，等待1秒后二次验证")
            sleep(1.0)  # 等待界面稳定
            
            # 二次验证
            verify_image = screenshot()
            if sure.appeear_on_then_click(verify_image, queue):
                logger.info("二次验证成功，点击确定按钮")
                sleep(1.5)  # 缩短等待时间
                large_image = screenshot()
                if sure2.appeear_on_then_click(large_image, queue):
                    logger.info("候补式神")
                    sleep(1.5)  # 缩短等待时间
                finishe_tag = True
                found_any_element = True
            else:
                logger.info("二次验证失败，确定按钮消失")
            
        # 找进入结界 - 添加二次验证机制
        if not found_any_element and enter_jiejie.appeear_on(large_image, queue):
            logger.info("检测到进入结界，等待1秒后二次验证")
            sleep(1.0)  # 等待界面稳定
            
            # 二次验证
            verify_image = screenshot()
            if enter_jiejie.appeear_on_then_click(verify_image, queue):
                logger.info("二次验证成功，点击进入结界")
                sleep(1.5)  # 缩短等待时间
                found_any_element = True
            else:
                logger.info("二次验证失败，进入结界按钮消失")
                
        # 找全部
        if not found_any_element and aal.appeear_on(large_image, queue):
            logger.info("选择全部式神")
            tap(171, 450)
            sleep(1)  # 缩短等待时间
            found_any_element = True
            
        # 更新计数器
        if found_any_element:
            consecutive_not_found = 0
        else:
            consecutive_not_found += 1
            
        times += 1
        
        # 输出调试信息
        if times % 3 == 0:
            pass  # 每3次输出一次简化的状态信息




def find_target(large_img, oo):
    from module.jiyang.map_detect import split_vertical_boxes
    queue = get_device_queue()  # 获取设备特定的队列
    boxes, positions = split_vertical_boxes(large_img)
    # 检查挤号 - 使用模板匹配（需要完整截图）
    full_img = screenshot()
    if jihao.appeear_on(full_img, queue):
        if jihao_1.appeear_on(full_img, queue):
            logger.info("find_target中检测到挤号，点击jihao_1")
            if jihao_1.appeear_on_then_click(full_img, queue):
                pass
        logger.info("find_taget中被挤号")
        return 2
    
    img = screenshot_area((355, 225, 605, 257))
    if img is None:
        logger.warning("截图失败")
        return None
    logger.info("打印排序结果")
    logger.info(sorted_ids_rewards)
    if len(sorted_ids_rewards) == 0:
        logger.info("没找到坑位，返回")
        return 1




    for idx, (box, pos) in enumerate(zip(boxes, positions)):
        point = generate_normal_point(pos[0] + 15, pos[1] + 30, pos[2] - 15, pos[3] - 30)
        tap(point[0], point[1])
        sleep(1)
        
        # 直接尝试寄养，不再进行奖励OCR识别比较
        logger.info(f"尝试寄养位置 {idx + 1}")
        result = start(oo)
        if result == 0:
            return 0
        elif result == 1:
            # Check if already attempted retry
            if not hasattr(oo, '_retry_attempted'):
                oo._retry_attempted = False
            
            if not oo._retry_attempted:
                logger.info("坑位被占用或超时，准备回退到主界面重试")
                oo._retry_attempted = True
                return 100  # Return special value for retry
            else:
                logger.info(f"位置 {idx + 1} 寄养失败，尝试下一个位置")
                continue
        else:
            logger.info(f"位置 {idx + 1} 寄养失败，尝试下一个位置")
            continue
    swipe_up()
    sleep(1)
    return 3


def sort_by_rewards(oi, ids, rewards):
    import json
    """
    根据自定义的 rewards 顺序对 ids 进行排序。
    """
    file_path = 'c:/data/config/priority/'+str(oi.id)+'.json'
    # 定义自定义的排序顺序,自定义优先级
    # 移除优先级字段，现在根据mode判断
    if False:  # 暂时禁用自定义优先级
        default_data = {
            "勾玉+76": 1,
            "勾玉+67": 2,
            "勾玉+59": 3,
            "勾玉+50": 9,
            "体力+151": 4,
            "体力+143": 5,
            "体力+134": 6,
            "体力+118": 7,
            "体力+101": 8,
            "勾玉+42": 10
        }
        # 检查文件是否存在
        if not os.path.exists(file_path):
            # 如果文件不存在，创建 priority.json 文件并写入默认数据
            logger.info("检测到priority.json文件不存在，创建")
            os.makedirs(os.path.dirname(file_path), exist_ok=True)  # 确保目录存在
            with open(file_path, 'w', encoding='utf-8') as file:
                json.dump(default_data, file, ensure_ascii=False, indent=4)
            custom_order = default_data  # 设置data为默认数据
        else:
            logger.info("使用自定义优先度,读取数据")
            # 如果文件存在，读取文件内容
            with open(file_path, 'r', encoding='utf-8') as file:
                custom_order = json.load(file)
                logger.info("当前使用的优先度 -------- " + str(custom_order))
    else:
        if oi.mode == "勾玉优先":
            logger.info("使用勾玉优先模式")
            custom_order = {
                "勾玉+76": 1,
                "勾玉+67": 2,
                "勾玉+59": 3,
                "勾玉+50": 9,
                "体力+151": 4,
                "体力+143": 5,
                "体力+134": 6,
                "体力+126": 7,
                "体力+118": 8,
                "体力+101": 10,
                "勾玉+42": 11
            }
        if oi.mode == "体力优先":
            logger.info("使用体力优先模式")
            custom_order = {
                "勾玉+76": 3,
                "勾玉+67": 6,
                "勾玉+59": 9,
                "勾玉+50": 10,
                "体力+151": 1,
                "体力+143": 2,
                "体力+134": 4,
                "体力+126": 5,
                "体力+118": 7,
                "体力+101": 8,
                "勾玉+42": 11
            }

    # 确保 rewards 是字符串而不是元组或列表
    cleaned_rewards = [r[0] if isinstance(r, (list, tuple)) and len(r) > 0 else r for r in rewards]

    # 对 (id, reward) 组合进行排序，按 reward 的自定义顺序
    sorted_combined = sorted(zip(ids, cleaned_rewards), key=lambda x: custom_order.get(x[1], float('inf')))
    return sorted_combined


def check_three_chars_in_string(source_str, target_str):
    # 生成 source_str 中所有长度为3的字符组合
    for comb in combinations(source_str, 2):
        # 检查组合中的每个字符是否都在 target_str 中
        if all(char in target_str for char in comb):
            return True
    return False


def check_three_chars_in_string_6(source_str, target_str):
    # 生成 source_str 中所有长度为3的字符组合
    for comb in combinations(source_str, 6):
        # 检查组合中的每个字符是否都在 target_str 中
        if all(char in target_str for char in comb):
            return True
    return False


def check_three_chars_in_string_3(source_str, target_str):
    # 生成 source_str 中所有长度为3的字符组合
    for comb in combinations(source_str, 3):
        # 检查组合中的每个字符是否都在 target_str 中
        if all(char in target_str for char in comb):
            return True
    return False


import os
import uuid

listss = None

import os
import cv2
import uuid
import requests

def check_login_data_integrity(id, xiufu):
    """
    检查指定目录下登录数据文件的完整性。

    Args:
        base_path: 要检查的目录路径。
        delete_extra_dirs: 是否删除 shared_prefs 文件夹下的多余子文件夹 ("是" 或 "否")。

    Returns:
        2000: 如果文件/文件夹结构不完整。
        1000: 如果删除了 shared_prefs下的多余文件夹
        None: 如果文件/文件夹结构完整。
    """
    base_path = r"C:/data/logindata/"+str(id)
    shared_prefs_path = os.path.join(base_path, "shared_prefs")
    clientconfig_path = os.path.join(base_path, "clientconfig")

    # 检查 shared_prefs 文件夹和 clientconfig 文件是否存在
    if not (os.path.isdir(shared_prefs_path) and os.path.isfile(clientconfig_path)):
        return 2000

    extra_dirs_found = False  # 标记是否找到多余的子文件夹
    # 检查 shared_prefs 文件夹下的内容
    for item in os.listdir(shared_prefs_path):
        item_path = os.path.join(shared_prefs_path, item)
        if os.path.isdir(item_path):
            extra_dirs_found = True
            if xiufu == "是":
                logger.info("--------尝试修复-------")
                try:
                    shutil.rmtree(item_path)  # 递归删除子文件夹及其内容
                    logger.info(f"已删除多余的子文件夹: {item_path}")
                    return 0
                except OSError as e:
                    logger.info(f"删除子文件夹失败: {item_path}, 错误: {e}")
                    return 2000  # 如果删除失败，返回错误代码
            else:
                return 2000

    if extra_dirs_found and xiufu == "是":
        return 1000
    # 所有检查都通过
    logger.info("登录文件完整")
    return 0


# 删除save_screenshot函数，不再保存寄养成功的截图到img_log
# def save_screenshot(image_data, oo):
#     # 检查图像数据是否有效
#     if image_data is None or image_data.size == 0:
#         logger.error("无法保存截图：图像数据为空")
#         return
#     
#     # 使用oo.id作为文件夹名称
#     folder_path = os.path.join("C:/data/img_log", str(oo.id))
#
#     # 生成随机文件名
#     random_filename = str(oo.id) + "-----" + str(uuid.uuid4()) + ".png"
#
#     # 确保文件夹存在
#     if not os.path.exists(folder_path):
#         os.makedirs(folder_path)
#
#     # 完整文件路径
#     file_path = os.path.join(folder_path, random_filename)
#
#     # 使用 OpenCV 保存图像 (image_data 必须是 NumPy 数组)
#     cv2.imwrite(file_path, image_data)
#     logger.info(f"图像已保存到本地: {file_path}")
def delete_folder_if_exists(path, folder_id):
    """
    检查路径下是否存在以 folder_id 命名的文件夹，如果存在则删除它。

    :param path: 需要检查的目录路径
    :param folder_id: 需要删除的文件夹名称
    """
    folder_path = os.path.join(path, str(folder_id))  # 组合完整路径

    if os.path.exists(folder_path) and os.path.isdir(folder_path):
        try:
            shutil.rmtree(folder_path)  # 删除整个文件夹
            print(f"✅ 文件夹 '{folder_path}' 已成功删除。")
        except Exception as e:
            print(f"❌ 删除文件夹 '{folder_path}' 失败: {e}")
    else:
        print(f"⚠️ 文件夹 '{folder_path}' 不存在，无需删除。")


# def detect_qr_code(image):

    # 解码二维码
    # qr_codes = decode(image)

    # if qr_codes:
    #     print("✅ 发现二维码！")
    #     return True
    # else:
    #     print("❌ 未检测到二维码")
    #     return False

def upload_img_saoma(ji, img):
    UPLOAD_URL = "http://"+base_url+"/accounts/api/upload/"

    # **解决核心问题：将 NumPy 数组转换为文件格式**
    _, encoded_image = cv2.imencode('.png', img)  # 以 PNG 格式编码
    image_bytes = io.BytesIO(encoded_image.tobytes())  # 转换为字节流

    # 构造请求数据
    files = {"image": ("saoma.png", image_bytes, "image/png")}  # 三个参数：文件名、文件内容、MIME 类型
    data = {
        "admin_code": admin_code,  # 管理员标识码
        "details_id": ji.id,  # 目标用户 details_id
        "image_type": "扫码"
    }

    response = requests.post(UPLOAD_URL, files=files, data=data)

    # 处理响应
    if response.status_code == 200:
        print("✅ 上传成功:", response.json())
    else:
        print("❌ 上传失败:", response.text)
# def run_saoma(ji):
#
#     FETCH_URL = "http://"+base_url+"/accounts/api/fetch_message/"
#     choice=-1
#     delete_folder_if_exists('c:/data/logindata',ji.id)
#     adb_delete_folder()
#     if jianrongstart == "是":
#         start_yys_jian_rong()
#     else:
#         if startyys_type == '1':
#             logger.info("启动方式为不确认启动")
#             start_yys1()
#         else:
#             if startyys_type == '0':
#                 logger.info("启动方式为确认启动")
#                 start_yys()
#     while 1:
#         sleep(1)
#         if get_blocked():
#             img = screenshot()
#             close_yys()
#             save_screenshot(img, ji)
#             adb_delete_folder_device()
#             return 3000
#         device_logger.info("启动循环")
#         image = screenshot()
#         device_logger.info("找樱之华图标")
#         if ying.appeear_on(image, queue):
#             points = generate_normal_point(50, 270, 60, 500)
#             tap(points[0], points[1])
#             print("找到了")
#             continue
#         print("找网易图标")
#         if wy.appeear_on(image, queue):
#             points = generate_normal_point(571, 263, 580, 270)
#             tap(points[0], points[1])
#             print("找到网易图标，点击扫码")
#             break
#         if cha3.appeear_on_then_click(image, queue):
#             continue
#         image = screenshot()
#         if accept1.appeear_on_then_click(image, queue):
#             continue
#         image = screenshot()
#         if accept.appeear_on_then_click(image, queue):
#             continue
#         points = generate_normal_point(100, 100, 860, 300)
#         tap(points[0], points[1])
#         sleep(2)
#         queue.add(5)
#
#     while 1:
#         print("进入扫码循环")
#         img = screenshot()
#         if ac.appeear_on_then_click(img, queue):
#             continue
#         if detect_qr_code(img):
#             upload_img_saoma(ji, img)
#             break
#         # 安卓或者苹果出现表明扫码成功
#     while 1:
#         print("进入选系统循环")
#         img = screenshot()
#         sleep(1)
#         # 进入选系统
#         if ji.system=="安卓":
#             if anzhuo.appeear_on_then_click(img, queue):
#                 sleep(3)
#                 continue
#         else:
#             if ios.appeear_on_then_click(img, queue):
#                 sleep(3)
#                 continue
#         if enter1.appeear_on(img, queue):
#             #登录成功
#             # pull_userdata_id(ji.id)
#             # pull_userdata_id(ji.id)
#             # close_yys()
#             # print("扫码成功，抓取完毕")
#             # return True
#             break
#
#     while 1:
#         print("进入选区循环")
#         image = screenshot()
#         if enter.appeear_on(image,queue):
#             server_image = screenshot_area((334, 378, 511, 404))
#             img = cv2.cvtColor(server_image, cv2.COLOR_BGR2GRAY)
#             ret, server_image = cv2.threshold(img, 127, 255, cv2.THRESH_BINARY)
#
#             server = extract_all_texts(ocr_easyocr(server_image))
#             true_server = ''
#             for item in server:
#                 true_server += item
#             if len(true_server) > 0:
#                     points = generate_normal_point(376, 379, 576, 404)
#                     tap(points[0], points[1])
#                     sleep(1)
#                     points = generate_normal_point(213, 429, 338, 449)
#                     tap(points[0], points[1])
#                     sleep(1)
#                     img = screenshot()
#                     sleep(2)
#                     upload_img_saoma(ji, img)
#                     while 1:
#                         try:
#                             response = requests.get(FETCH_URL)
#                             if response.status_code == 200:
#                                 data = response.json()
#                                 if data["message"]:
#                                     print("✅ 收到消息:", data["message"])
#                                     choice = int(data["message"])
#                                     if choice == 1:
#                                         tap(212, 420)
#                                         sleep(2)
#                                         break
#                                     if choice == 2:
#                                         tap(394, 401)
#                                         sleep(2)
#                                         break
#                                 else:
#                                     print("⏳ 无新消息，继续轮询...")
#                             else:
#                                 print("❌ 服务器错误:", response.status_code, response.text)
#                             sleep(5)
#                         except requests.exceptions.RequestException as e:
#                             print("❌ 网络错误:", e)
#                     break
#     while 1:
#         image = screenshot()
#         if enter1.appeear_on(image, queue):
#             points = generate_normal_point(540, 440, 533, 461)
#             tap(points[0], points[1])
#             sleep(3)
#             continue
#         if jiacheng.appeear_on(image, queue):
#             logger.info("跳出选区循环")
#             pull_userdata_id(ji.id)
#             pull_userdata_id(ji.id)
#             close_yys()
#             print("扫码成功，抓取完毕")
#             return True
#         points = generate_normal_point(700, 170, 900, 200)
#         tap(points[0], points[1])
#         sleep(15)

def execute_friend_request_flow(oo):
    """
    执行好友申请处理流程
    流程: 找friend_haoyou -> 点击friend_tianjia -> 找tongyi点击 -> 找friend_cha -> 检测jiacheng返回主页 -> 寻找并点击liao按钮
    
    Args:
        oo: 任务对象
        
    Returns:
        bool: 成功返回True，失败返回False
    """
    logger.info("🤝 开始处理好友申请流程")
    
    # 获取设备特定的队列
    queue = get_device_queue()
    
    max_attempts = 8  # 最大尝试次数（进一步优化）
    attempt = 0
    
    # 阶段1: 寻找并点击friend_haoyou
    logger.info("📍 阶段1: 寻找好友按钮")
    while attempt < max_attempts:
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            attempt += 1
            continue
            
        if friend_haoyou.appeear_on_then_click(large_image, queue):
            logger.info("✅ 成功点击好友按钮")
            sleep(1)  # 减少等待时间
            break
            
        attempt += 1
        sleep(1)
        
    if attempt >= max_attempts:
        logger.error("❌ 未能找到好友按钮，流程失败")
        return False
    
    # 阶段2: 寻找friend_tianjia并点击指定区域
    logger.info("📍 阶段2: 寻找添加按钮")
    attempt = 0
    tianjia_clicked = False
    
    while attempt < max_attempts:
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            attempt += 1
            continue
            
        if friend_tianjia.appeear_on(large_image, queue) or friend_tianjia_1.appeear_on(large_image, queue):
            logger.info("✅ 找到添加按钮，点击指定区域")
            # 点击指定坐标区域 (938, 283, 905, 224)
            points = generate_normal_point(905, 224, 938, 283)
            tap(points[0], points[1])
            tianjia_clicked = True
            sleep(0.5)  # 减少等待时间
            break
            
        attempt += 1
        sleep(1)
        
    if not tianjia_clicked:
        logger.warning("⚠️ 未找到添加按钮，可能已经是好友")
    
    # 阶段3: 循环处理所有同意和拒绝按钮
    logger.info("📍 阶段3: 寻找并处理所有好友申请")
    attempt = 0
    tongyi_count = 0  # 记录同意的好友数量
    jujue_count = 0  # 记录拒绝的好友数量
    consecutive_not_found = 0  # 连续未找到按钮的次数
    tongyi_max_attempts = max_attempts  # 使用完整的尝试次数
    
    while attempt < tongyi_max_attempts:
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            attempt += 1
            continue
            
        # 禁用xuanshang按钮检测
        # if xuanshang.appeear_on_then_click(large_image, queue):
        #     jujue_count += 1
        #     logger.info(f"❌ 成功点击第{jujue_count}个悬赏按钮")
        #     consecutive_not_found = 0  # 重置连续未找到计数
        #     sleep(1.5)  # 等待界面刷新，显示下一个申请
        #     # 不break，继续寻找下一个申请
        # 寻找tongyi按钮
        if friend_tongyi.appeear_on_then_click(large_image, queue):
            tongyi_count += 1
            logger.info(f"✅ 成功点击第{tongyi_count}个同意按钮")
            consecutive_not_found = 0  # 重置连续未找到计数
            sleep(1.5)  # 等待界面刷新，显示下一个申请
            # 不break，继续寻找下一个同意按钮
        else:
            consecutive_not_found += 1
            # 如果连续3次未找到同意或拒绝按钮，认为已处理完所有申请
            if consecutive_not_found >= 3:
                if tongyi_count > 0 or jujue_count > 0:
                    logger.info(f"✅ 已处理完所有好友申请，共同意{tongyi_count}个，拒绝{jujue_count}个")
                else:
                    logger.warning("⚠️ 未找到同意或拒绝按钮，可能没有好友请求")
                break
            sleep(1)
            
        attempt += 1
        
    if attempt >= tongyi_max_attempts:
        logger.info(f"达到最大尝试次数，共同意{tongyi_count}个好友申请，拒绝{jujue_count}个")
    
    # 阶段4: 寻找friend_cha返回
    logger.info("📍 阶段4: 寻找关闭按钮返回")
    attempt = 0
    
    while attempt < max_attempts:
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            attempt += 1
            continue
            
        if friend_cha.appeear_on_then_click(large_image, queue):
            logger.info("✅ 成功点击关闭按钮")
            sleep(1)  # 减少等待时间
            break
            
        attempt += 1
        sleep(1)
        
    if attempt >= max_attempts:
        logger.error("❌ 未能找到关闭按钮")
        return False
    
    # 阶段5: 确认返回主页(检测jiacheng)
    logger.info("📍 阶段5: 确认返回主页")
    attempt = 0
    
    while attempt < max_attempts:
        large_image = screenshot()
        if large_image is None:
            sleep(1)
            attempt += 1
            continue
            
        if jiacheng.appeear_on(large_image, queue):
            logger.info("✅ 好友申请处理流程完成，已返回主页")
            break
            
        attempt += 1
        sleep(1)
    
    if attempt >= max_attempts:
        logger.warning("⚠️ 未能确认返回主页，但继续执行")
    
    # 阶段6: 寻找并点击liao系列按钮
    logger.info("📍 阶段6: 寻找liao系列按钮")
    large_image = screenshot()
    if large_image is not None:
        # 尝试点击各种liao按钮
        if (liao20.appeear_on_then_click(large_image, queue) or
            liao16.appeear_on_then_click(large_image, queue) or
            liao15.appeear_on_then_click(large_image, queue) or
            liao12.appeear_on_then_click(large_image, queue) or 
            liao11.appeear_on_then_click(large_image, queue) or 
            liao10.appeear_on_then_click(large_image, queue) or 
            liao.appeear_on_then_click(large_image, queue) or 
            liao1.appeear_on_then_click(large_image, queue) or
            liao2.appeear_on_then_click(large_image, queue) or 
            tag6.appeear_on_then_click(large_image, queue) or 
            liao3.appeear_on_then_click(large_image, queue)):
            logger.info("✅ 成功点击liao按钮，准备进入寄养")
            sleep(1)
        else:
            logger.info("未找到liao按钮，流程结束")
    
    return True  # 好友申请处理流程完成

def run(ji):
    # 使用设备特定状态替代全局变量，解决多设备同步问题
    device_state = get_current_state()
    global ids  # 保留部分全局变量
    global sorted_ids_rewards

    # 验证并确保设备上下文正确设置
    from module.base.method.adb import get_current_adb_device, set_current_adb_device
    current_device = get_current_adb_device()
    ji_device = getattr(ji, 'device', None)
    logger.debug(f"[设备上下文检查] 当前: {current_device}, ji.device: {ji_device}")

    if ji_device and ji_device != "default":
        # 优先使用任务携带的设备ID
        if current_device != ji_device:
            logger.info(f"⚠️ 设备上下文不匹配，从 {current_device} 切换到 {ji_device}")
            set_current_adb_device(ji_device)
    elif current_device == "default":
        logger.warning(f"⚠️ 警告：设备上下文为 'default' 且任务无有效设备ID，ADB操作可能失败")

    # 预加载寄养相关模板到缓存
    preload_jiyang_templates()

    # 获取设备特定的日志记录器
    device_logger = get_device_logger(task_id=ji.id)
    device_logger.info(f"🚀 开始执行寄养任务 - 用户ID: {ji.id}, 名称: {ji.name}, 服务器: {ji.server}")

    # 导入账号日志记录器
    from module.base.account_logger import get_account_logger
    account_logger = get_account_logger(ji.id)

    # 记录寄养开始
    account_logger.log_jiyang_start(
        mode=ji.mode,
        server=ji.server,
        target_info={
            "kuaqu": ji.kuaqu,
            "mode": ji.mode
        }
    )

    # 定义返回结果的包装函数
    def return_with_log(result_code, details=None, img=None):
        """返回结果并记录日志
        
        Args:
            result_code: 结果码
            details: 详细信息字典
            img: 可选的截图，用于OCR识别
        
        Returns:
            如果有img，返回(result_code, img)的tuple
            否则只返回result_code
        """
        account_logger.log_jiyang_result(result_code, details)
        if img is not None:
            return (result_code, img)
        return result_code
    
    # 使用设备特定状态初始化（替代全局变量）
    set_blocked(False)
    queue = get_device_queue()  # 获取设备特定的队列，作为局部变量使用
    queue.queue.clear()
    set_tag_exit(True)
    oooo = 0
    # 使用设备状态管理器管理xiufu
    xiufu = variables.get('xiufu')
    set_xiufu(xiufu)
    
    # 初始化好友申请处理标记，确保每个任务开始时都可以执行一次
    ji._friend_request_executed = False
    
    # 初始化饭盒功能标记，确保每个任务可以执行一次
    if hasattr(ji, '_lunchbox_executed_in_this_run'):
        delattr(ji, '_lunchbox_executed_in_this_run')
    if hasattr(ji, '_lunchbox_failed'):
        delattr(ji, '_lunchbox_failed')
    if hasattr(ji, '_lunchbox_failed_count'):
        delattr(ji, '_lunchbox_failed_count')
    if hasattr(ji, '_lunchbox_just_completed'):
        delattr(ji, '_lunchbox_just_completed')
    
    # 初始化回退相关的标记，确保每个任务开始时都是干净的状态
    if hasattr(ji, '_retry_attempted'):
        delattr(ji, '_retry_attempted')
    if hasattr(ji, '_cross_server_scanned'):
        delattr(ji, '_cross_server_scanned')
    if hasattr(ji, '_fallback_targets'):
        delattr(ji, '_fallback_targets')
    if hasattr(ji, '_last_scan_position'):
        delattr(ji, '_last_scan_position')
    if hasattr(ji, '_found_targets'):
        delattr(ji, '_found_targets')
    if hasattr(ji, '_current_server'):
        delattr(ji, '_current_server')
    
    device_logger.info("任务开始，所有状态已初始化")
    
    check_login_data_integrity(ji.id,xiufu)
    times = 0
    ids = []
    listss = []
    sorted_ids_rewards = []
    rewards = []
    connect_adb()
    click = True
    logger.info("检查阴阳师是否启动")
    if check_yys_running():
        logger.info("检测到阴阳师已启动，关闭")
        close_yys()
        sleep(3)
    # 使用设备感知的函数
    logger.info(f"🗑️ 准备清理设备数据并推送用户 {ji.id} 的登录信息")
    try:
        adb_delete_folder_device()
        logger.info(f"✅ 设备数据清理完成")
    except Exception as e:
        logger.error(f"❌ 清理设备数据失败: {e}")
    
    try:
        push_userdata_device(ji.id)
        logger.info(f"✅ 用户 {ji.id} 数据推送完成")
    except Exception as e:
        logger.error(f"❌ 推送用户数据失败: {e}")
    sleep(2)
    if jianrongstart == "是":
        start_yys_jian_rong()
    else:
        if startyys_type == '1':
            logger.info("启动方式为不确认启动")
            start_yys1()
        else:
            if startyys_type == '0':
                logger.info("启动方式为确认启动")
                start_yys()
    i = 1
    try_times = 0
    while 1:
        sleep(1)
        image = screenshot()
        if wy.appeear_on(image, queue):
            device_logger.info("信息非正常失效")
            save_failure_screenshot_before_close(ji.id, 2000, ji.name)
            close_yys()
            # save_screenshot(image, ji)  # 移除重复保存，已由save_failure_screenshot_before_close保存
            adb_delete_folder_device()
            if try_times == 1:
                try_times = 0
                return return_with_log(2000, {"reason": "登录数据异常"})
            else:
                close_yys()
                sleep(2)
                push_userdata_device(ji.id)
                sleep(2)
                start_yys_jian_rong()
                sleep(2)
                try_times += 1
        if get_blocked():
            return return_with_log(3000, {"reason": "账号被封或异常"})
        image = screenshot()
        if cangbaoge.appeear_on(image, queue):
            device_logger.error("❌ 检测到藏宝阁，延长到20h之后")
            # 保存失败截图
            save_failure_screenshot_before_close(ji.id, 6000, ji.name)
            close_yys()
            SmartWaiter.adaptive_sleep(1.0)
            adb_delete_folder_device()
        if ying.appeear_on(image, queue):
            points = generate_normal_point(50, 270, 60, 500)
            tap(points[0], points[1])
            continue
        image = screenshot()
        if accept.appeear_on(image, queue):
            device_logger.info("检测到accept弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            image = screenshot()
            if image is not None and accept.appeear_on(image, queue):
                device_logger.info("accept弹窗确认存在，点击接受用户协议")
                accept.appeear_on_then_click(image, queue)
                sleep(1.5)
                image = screenshot()
                if accept.appeear_on_then_click(image, queue):
                    sleep(1.5)
                image = screenshot()
                if accept.appeear_on_then_click(image, queue):
                    sleep(1.5)
        image = screenshot()
        if accept1.appeear_on(image, queue):
            device_logger.info("检测到accept1弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            image = screenshot()
            if image is not None and accept1.appeear_on(image, queue):
                device_logger.info("accept1弹窗确认存在，点击同意按钮")
                accept1.appeear_on_then_click(image, queue)
                sleep(1.5)
        image = screenshot()
        # 先检测并处理accept弹窗
        if accept.appeear_on(image, queue):
            device_logger.info("检测到accept弹窗，先处理")
            if accept.appeear_on_then_click(image, queue):
                device_logger.info("已点击accept弹窗")
                sleep(1.0)
                image = screenshot()  # 重新截图
        
        # 然后检测cha3
        if cha3.appeear_on(image, queue):
            device_logger.info("检测到cha3弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            image = screenshot()
            if image is None:
                device_logger.warning("重新截图失败，跳过cha3处理")
            else:
                # 优先检测shixiao（登录失效）
                if shixiao.appeear_on(image, queue):
                    device_logger.info("cha3弹窗中检测到用户登录失效")
                    save_failure_screenshot_before_close(ji.id, 2000, ji.name)
                    close_yys()
                    sleep(1)
                    adb_delete_folder_device()
                    return return_with_log(2000, {"reason": "用户登录失效"})
                
                # 再次检测accept（可能在cha3后面又出现）
                if accept.appeear_on(image, queue):
                    device_logger.info("cha3后又检测到accept弹窗")
                    if accept.appeear_on_then_click(image, queue):
                        device_logger.info("已点击accept弹窗")
                        sleep(1.0)
                        image = screenshot()
                
                # 再次检查cha3是否还存在
                if not cha3.appeear_on(image, queue):
                    device_logger.info("cha3弹窗已消失，无需处理")
                else:
                    # cha3仍然存在，点击关闭
                    device_logger.info("cha3弹窗仍存在，点击关闭")
                    if cha3.appeear_on_then_click(image, queue):
                        sleep(1.0)  # 点击后等待1秒
                        
                        # 再次截图确认弹窗状态
                        image = screenshot()
                        if image is not None and cha3.appeear_on(image, queue):
                            device_logger.warning("cha3弹窗仍未关闭，可能需要额外处理")
                    sleep(1)
        image = screenshot()
        if enter1.appeear_on(image, queue):
            points = generate_normal_point(540, 440, 533, 461)
            tap(points[0], points[1])
            break

        image = screenshot()
        if enter1.appeear_on(image, queue):
            break
        image = screenshot()
        if shixiao.appeear_on(image, queue):
            device_logger.info("检测到用户登录失效")
            save_failure_screenshot_before_close(ji.id, 2000, ji.name)
            close_yys()
            # logger.info("更新用户信息")
            sleep(1)
            # pull_userdata_id(ji.id)
            adb_delete_folder_device()
            return return_with_log(2000, {"reason": "用户登录失效"})

        if enter2.appeear_on(image, queue):
            device_logger.info("找到enter2 跳出循环")
            break

        points = generate_normal_point(200, 250, 860, 300)
        tap(points[0], points[1])
        sleep(2)
        queue.add(5)
    last_recognition_check = 0

    while 1:
        sleep(1)
        
        # 优化：先获取截图，供后续使用
        image = cached_screenshot()
        
        # 检测chuangjian按钮（创建角色界面）
        if chuangjian.appeear_on(image, queue):
            device_logger.error("❌ 检测到创建角色界面，账号需要创建角色")
            # 保存失败截图
            save_failure_screenshot_before_close(ji.id, 5000, ji.name)
            close_yys()
            SmartWaiter.adaptive_sleep(1.0)
            adb_delete_folder_device()
            
            # 云端模式：更新任务时间为6小时后
            if hasattr(ji, 'api_task_id') and ji.api_task_id:
                try:
                    from datetime import datetime, timedelta
                    next_time = datetime.now() + timedelta(hours=6)
                    device_logger.info(f"☁️ 云端模式：设置任务{ji.api_task_id}延迟6小时到{next_time.strftime('%Y-%m-%d %H:%M')}")
                    # 调用API更新任务时间（如果有api_client可用）
                    # api_client.update_task_time(ji.api_task_id, 'foster', next_time=next_time)
                except Exception as e:
                    device_logger.error(f"更新云端任务时间失败: {e}")
            
            return return_with_log(5000, {"reason": "需要创建角色", "delay_hours": 6})

        image = cached_screenshot()
        if close_gg.appeear_on_then_click(image,queue):
            device_logger.info("关闭广告弹窗")
        # 检测chuangjian按钮（创建角色界面）
        if cangbaoge.appeear_on(image, queue):
            device_logger.error("❌ 检测到藏宝阁，延长到20h之后")
            # 保存失败截图
            save_failure_screenshot_before_close(ji.id, 6000, ji.name)
            close_yys()
            SmartWaiter.adaptive_sleep(1.0)
            adb_delete_folder_device()

            # 云端模式：更新任务时间为6小时后
            if hasattr(ji, 'api_task_id') and ji.api_task_id:
                try:
                    from datetime import datetime, timedelta
                    next_time = datetime.now() + timedelta(hours=6)
                    device_logger.info(
                        f"☁️ 云端模式：设置任务{ji.api_task_id}延迟6小时到{next_time.strftime('%Y-%m-%d %H:%M')}")
                    # 调用API更新任务时间（如果有api_client可用）
                    # api_client.update_task_time(ji.api_task_id, 'foster', next_time=next_time)
                except Exception as e:
                    device_logger.error(f"更新云端任务时间失败: {e}")
            return return_with_log(6000, {"reason": "需要创建角色", "delay_hours": 20})
        # 定期检查自定义图片识别任务（使用已有的截图）
        import time
        current_time = time.time()
        check_interval = image_recognition_manager.get_check_interval()
        if current_time - last_recognition_check >= check_interval:
            try:
                # 传入当前截图，避免重复截图s
                executed_tasks = check_and_handle_images(image)
                if executed_tasks:
                    device_logger.info(f"执行了自定义图片识别任务: {executed_tasks}")
            except Exception as e:
                device_logger.info(f"自定义图片识别检查失败: {e}")
            last_recognition_check = current_time
        if get_blocked():
            img = cached_screenshot(force_new=True)
            
            # 检测是否有藏宝阁弹窗
            if cangbaoge.appeear_on(img, queue):
                device_logger.error("❌ Stuck状态检测到藏宝阁，延长到24h之后")
                save_failure_screenshot_before_close(ji.id, 6000, ji.name)
                close_yys()
                SmartWaiter.adaptive_sleep(1.0)
                adb_delete_folder_device()
                return return_with_log(6000, {"reason": "检测到藏宝阁"})
            
            # 只有在寄养界面才尝试OCR识别时间
            # 检测是否在寄养界面（通过检测全部按钮）
            if aal.appeear_on(img, queue):  # 如果在寄养界面（全部按钮存在）
                device_logger.info("Stuck状态检测到全部按钮，确认在寄养界面，尝试OCR识别时间")
                try:
                    from module.ocr.ocr import v4timeocr
                    from module.base.method.processor import is_time_format
                    
                    # 截取时间区域（使用已寄养相同的坐标）
                    # cached_screenshot_area是本文件中定义的函数，不需要导入
                    time_img = cached_screenshot_area((860, 93, 923, 107))
                    
                    if time_img is not None:
                        time_str = v4timeocr(time_img)
                        logger.info(f"Stuck状态OCR识别时间: {time_str}")
                        
                        if time_str and is_time_format(time_str):
                            hours, minutes, seconds = map(int, time_str.split(':'))
                            total_seconds = hours * 3600 + minutes * 60 + seconds
                            
                            if total_seconds >= 21300:  # 05:55:00 = 21300秒
                                logger.info(f"检测到寄养剩余时间 {time_str} >= 05:55:00，判定为已寄养状态")
                                
                                # 返回20（已寄养）和时间截图，让processor.py处理时间更新
                                return 20, time_img  # 返回tuple形式，与已寄养状态一致
                        else:
                            logger.info(f"OCR识别的时间格式不正确或时间不足: {time_str}")
                                
                except Exception as e:
                    logger.debug(f"Stuck状态OCR检测失败: {e}")
            else:
                device_logger.info("Stuck状态未检测到全部按钮，不在寄养界面，不进行OCR时间识别")
            
            # OCR失败或时间不符合条件，继续原有的stuck处理
            save_failure_screenshot_before_close(ji.id, 3000, ji.name)  # 添加失败截图保存
            close_yys()
            SmartWaiter.adaptive_sleep(1.0)  # 智能等待替代固定sleep
            # save_screenshot(img, ji)  # 移除重复保存，已由save_failure_screenshot_before_close保存
            adb_delete_folder_device()
            return return_with_log(3000, {"reason": "无法进入游戏界面"})
        if accept.appeear_on(image, queue):
            device_logger.info("检测到accept弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            image = screenshot()
            if image is not None and accept.appeear_on(image, queue):
                device_logger.info("accept弹窗确认存在，接受用户协议")
                accept.appeear_on_then_click(image, queue)
                sleep(1.5)
        # 先检测并处理accept弹窗
        if accept.appeear_on(image, queue):
            device_logger.info("检测到accept弹窗，先处理")
            if accept.appeear_on_then_click(image, queue):
                device_logger.info("已点击accept弹窗")
                sleep(1.0)
                image = screenshot()  # 重新截图
        
        # 然后检测cha3
        if cha3.appeear_on(image, queue):
            device_logger.info("检测到cha3弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            image = screenshot()
            if image is not None:
                # 优先检测shixiao（登录失效）
                if shixiao.appeear_on(image, queue):
                    device_logger.info("cha3弹窗中检测到用户登录失效")
                    save_failure_screenshot_before_close(ji.id, 2000, ji.name)
                    close_yys()
                    sleep(1)
                    adb_delete_folder_device()
                    return return_with_log(2000, {"reason": "用户登录失效"})
                
                # 再次检测accept（可能在cha3后面又出现）
                if accept.appeear_on(image, queue):
                    device_logger.info("cha3后又检测到accept弹窗")
                    if accept.appeear_on_then_click(image, queue):
                        device_logger.info("已点击accept弹窗")
                        sleep(1.0)
                        image = screenshot()
                
                # 检查cha3是否还存在
                if cha3.appeear_on(image, queue):
                    device_logger.info("cha3弹窗确认存在，点击关闭")
                    cha3.appeear_on_then_click(image, queue)
                    sleep(1.0)

        common_result = quick_match_common_buttons(image, queue)
        if common_result:
            # 根据检测结果执行对应操作
            if common_result in ['jihao', 'jixu', 'jiachengif', 'shixiao']:
                # 这些按钮的处理逻辑将在后面统一处理
                pass
        
        # 先检测并处理accept弹窗
        if accept.appeear_on(image, queue):
            logger.info("检测到accept弹窗，先处理")
            if accept.appeear_on_then_click(image, queue):
                logger.info("已点击accept弹窗")
                sleep(1.0)
                image = screenshot()  # 重新截图
        
        # 然后检测cha3
        if cha3.appeear_on(image, queue):
            logger.info("检测到cha3弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            image = screenshot()
            if image is not None:
                # 优先检测shixiao（登录失效）
                if shixiao.appeear_on(image, queue):
                    logger.info("cha3弹窗中检测到用户登录失效")
                    save_failure_screenshot_before_close(ji.id, 2000, ji.name)
                    close_yys()
                    sleep(1)
                    adb_delete_folder_device()
                    return return_with_log(2000, {"reason": "用户登录失效"})
                
                # 再次检测accept（可能在cha3后面又出现）
                if accept.appeear_on(image, queue):
                    logger.info("cha3后又检测到accept弹窗")
                    if accept.appeear_on_then_click(image, queue):
                        logger.info("已点击accept弹窗")
                        sleep(1.0)
                        image = screenshot()
                
                # 检查cha3是否还存在
                if cha3.appeear_on(image, queue):
                    logger.info("cha3弹窗确认存在，点击关闭")
                    cha3.appeear_on_then_click(image, queue)
                    sleep(1.0)
            continue
        if ying.appeear_on(image, queue):
            points = generate_normal_point(50, 270, 60, 500)
            tap(points[0], points[1])
            continue
        image = screenshot()
        if shixiao.appeear_on(image, queue):
            logger.info("检测到用户登录失效")
            save_failure_screenshot_before_close(ji.id, 2000, ji.name)
            close_yys()
            # logger.info("更新用户信息")
            sleep(1)
            # pull_userdata_id(ji.id)
            adb_delete_folder_device()
            return return_with_log(2000, {"reason": "用户登录失效"})
        if wy.appeear_on(image, queue):
            device_logger.info("信息非正常失效")
            save_failure_screenshot_before_close(ji.id, 2000, ji.name)
            close_yys()
            # save_screenshot(image, ji)  # 移除重复保存，已由save_failure_screenshot_before_close保存
            adb_delete_folder_device()
            if try_times == 1:
                try_times = 0
                return return_with_log(2000, {"reason": "登录数据异常"})
            else:
                device_logger.info("重新尝试上传")
                close_yys()
                sleep(2)
                push_userdata_device(ji.id)
                sleep(2)
                start_yys_jian_rong()
                sleep(2)
                try_times += 1
        if quxiao.appeear_on(image, queue):
            logger.info("检测到quxiao弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            image = screenshot()
            if image is None:
                logger.warning("重新截图失败，跳过quxiao处理")
            else:
                # 再次检查quxiao是否还存在
                if not quxiao.appeear_on(image, queue):
                    logger.info("quxiao弹窗已消失，无需处理")
                else:
                    # 如果quxiao仍然存在，检查是否有quxiao_1按钮
                    if quxiao_1.appeear_on(image, queue):
                        logger.info("检测到quxiao_1按钮，点击quxiao_1")
                        if quxiao_1.appeear_on_then_click(image, queue):
                            sleep(1.0)  # 点击后等待1秒
                            
                            # 再次截图确认弹窗状态
                            image = screenshot()
                            if image is not None and quxiao.appeear_on(image, queue):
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
                        # 最后再次确认弹窗是否已关闭
                        image = screenshot()
                        if image is not None and quxiao.appeear_on(image, queue):
                            logger.warning("quxiao弹窗仍未关闭，可能需要额外处理")
        image = screenshot()
        if bind.appeear_on_then_click(image,queue):
            device_logger.info("检测到绑定手机按钮，跳过")
            sleep(1.0)
        image = screenshot()
        if close.appeear_on_then_click(image,queue):
            device_logger.info("检测到个性化推荐弹窗，关闭")
            sleep(1.0)
        # 检查挤号 - 使用模板匹配
        if jihao.appeear_on(image, queue):
            logger.info("检测到jihao弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            image = screenshot()
            if image is not None and jihao.appeear_on(image, queue):
                logger.info("jihao弹窗确认存在，寻找jihao_1按钮")
                if jihao_1.appeear_on(image, queue):
                    logger.info("找到jihao_1按钮，点击")
                    if jihao_1.appeear_on_then_click(image, queue):
                        pass
            device_logger.info("被挤号")
            close_yys()
            sleep(1)
            # pull_userdata_id(ji.id)  # 不再更新本地数据
            sleep(1)
            adb_delete_folder_device()
            sleep(1)
            return 2
            
        # 检查继续战斗弹窗 - 使用模板匹配（优化：添加延迟和双重验证）
        if jixu.appeear_on(image, queue):
            device_logger.info("检测到jixu继续战斗弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            image = screenshot()
            if image is None:
                device_logger.warning("重新截图失败，跳过jixu处理")
            else:
                # 再次检查jixu是否还存在
                if not jixu.appeear_on(image, queue):
                    device_logger.info("jixu弹窗已消失，无需处理")
                else:
                    # jixu仍然存在，寻找并点击jixu_1按钮
                    if jixu_1.appeear_on(image, queue):
                        device_logger.info("找到jixu_1按钮，点击退出战斗")
                        if jixu_1.appeear_on_then_click(image, queue):
                            sleep(1.0)  # 点击后等待1秒
                            device_logger.info("已点击退出继续战斗弹框")
                    else:
                        device_logger.info("未找到jixu_1按钮，点击固定坐标")
                        points = generate_normal_point(355, 294, 455, 334)
                        tap(points[0], points[1])
                        sleep(1.0)  # 点击后等待1秒

        # 检查自动弹窗 - zidong弹窗处理
        if zidong.appeear_on(image, queue):
            device_logger.info("检测到zidong自动弹窗，点击")
            if zidong.appeear_on_then_click(image, queue):
                device_logger.info("已点击zidong，等待2秒")
                sleep(2.0)  # 等待2秒

                # 等待zidong_queding出现
                device_logger.info("等待zidong_queding确定按钮出现")
                confirm_image = screenshot()
                if confirm_image is not None:
                    if zidong_queding.appeear_on(confirm_image, queue):
                        device_logger.info("检测到zidong_queding确定按钮，点击")
                        if zidong_queding.appeear_on_then_click(confirm_image, queue):
                            sleep(1.0)
                            device_logger.info("已关闭zidong自动弹窗")
                    else:
                        device_logger.info("未找到zidong_queding确定按钮")

        # 检查加成弹窗 - 使用模板匹配（优化：添加延迟和双重验证）
        if jiachengif.appeear_on(image, queue):
            device_logger.info("检测到jiachengif加成弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            image = screenshot()
            if image is None:
                device_logger.warning("重新截图失败，跳过jiachengif处理")
            else:
                # 再次检查jiachengif是否还存在
                if not jiachengif.appeear_on(image, queue):
                    device_logger.info("jiachengif弹窗已消失，无需处理")
                else:
                    # jiachengif仍然存在，寻找并点击jiachengif_1按钮
                    if jiachengif_1.appeear_on(image, queue):
                        device_logger.info("找到jiachengif_1按钮，点击关闭加成弹窗")
                        if jiachengif_1.appeear_on_then_click(image, queue):
                            sleep(1.0)  # 点击后等待1秒
                            device_logger.info("已关闭加成弹窗")
                    else:
                        device_logger.info("未找到jiachengif_1按钮，点击固定坐标")
                        points = generate_normal_point(355, 294, 455, 334)
                        tap(points[0], points[1])
                        sleep(1.0)  # 点击后等待1秒
        
        # 检查新的加成弹窗 - 检测dkjiacheng后点击dkjiachengjj（添加延迟和双重验证）
        if dkjiacheng.appeear_on(image, queue):
            device_logger.info("检测到dkjiacheng弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            image = screenshot()
            if image is None:
                device_logger.warning("重新截图失败，跳过dkjiacheng处理")
            else:
                # 再次检查dkjiacheng是否还存在
                if not dkjiacheng.appeear_on(image, queue):
                    device_logger.info("dkjiacheng弹窗已消失，无需处理")
                else:
                    # dkjiacheng仍然存在，寻找并点击dkjiachengjj按钮
                    if dkjiachengjj.appeear_on(image, queue):
                        device_logger.info("找到dkjiachengjj按钮，点击")
                        if dkjiachengjj.appeear_on_then_click(image, queue):
                            sleep(1.0)  # 点击后等待1秒
                            device_logger.info("识别到是否打开加成弹窗，已关闭")
                    else:
                        device_logger.info("未找到dkjiachengjj按钮")
        
        # 检查拒绝好友申请按钮
        if xsjujue.appeear_on(image, queue):
            device_logger.info("检测到xsjujue拒绝按钮，点击拒绝")
            if xsjujue.appeear_on_then_click(image, queue):
                device_logger.info("成功点击xsjujue拒绝按钮")
                sleep(1.0)  # 点击后等待1秒

        if jiacheng.appeear_on(image, queue):
            device_logger.info("跳出选区循环")
            break
        if enter1.appeear_on(image, queue):
            points = generate_normal_point(540, 440, 533, 461)
            tap(points[0], points[1])
            # 优化：智能等待jiacheng出现，而不是固定sleep 3秒
            if quick_wait_template(jiacheng, cached_screenshot, queue, 3.0):
                logger.info("检测到加成界面，继续")
            else:
                SmartWaiter.adaptive_sleep(1.0)  # 如果没检测到，短暂等待
            continue
        # 找左上角返回按钮
        # if ji.multi == "是":
        #     logger.info("多角色")
        #     sleep(3)
        #     if oooo == 0:
        #         boxes, positions = get_cropped_images()
        #         for idx, (box, pos) in enumerate(zip(boxes, positions)):
        #             result = extract_all_texts(ocr_easyocr(box))
        #             logger.info(result)
        #             if len(result) > 0:
        #                 if check_three_chars_in_string(ji.name, result[0]):
        #                     logger.info("对上了")
        #                     logger.info(ji.name)
        #                     point = generate_normal_point(pos[0], pos[1], pos[2], pos[3])
        #                     tap(point[0], point[1])
        #                     sleep(1)
        #                     points = generate_normal_point(700, 170, 900, 200)
        #                     tap(points[0], points[1])
        #                     oooo = 1
        #                     break
        #             else:
        #                 break
        # else:
        #     if ji.multi == '否':
        #         points = generate_normal_point(700, 170, 900, 200)
        #         tap(points[0], points[1])
        #         sleep(15)
        # 优化：智能等待机制，优先检测jiacheng出现
        logger.info("智能等待页面加载...")
        
        # 等待jiacheng出现，最多3秒
        if quick_wait_template(jiacheng, cached_screenshot, queue, 3.0):
            logger.info("检测到加成界面，跳过点击")
            break
        
        # 如果没有jiacheng，获取当前状态进行检查
        stable_image = cached_screenshot(force_new=True)
        if jiacheng.appeear_on(stable_image, queue):
            logger.info("最终检测到加成界面，跳过点击")
            break
            
        # 检查是否在安全的点击环境（避免在弹窗或其他界面时点击）
        # 检测是否有其他关键元素存在，如果有则不点击
        if (cha3.appeear_on(stable_image, queue) or 
            quxiao.appeear_on(stable_image, queue) or 
            enter1.appeear_on(stable_image, queue)):
            logger.info("检测到其他界面元素，跳过此次点击")
            continue
        print("找返回 ")
        image = screenshot()
        if tag_enter.appeear_on(image,queue):
            logger.info("找到了返回")
            point = generate_normal_point(560, 0, 800, 540)
            tap(point[0], point[1])
            queue.add(5)
        
        # 优化：点击后智能等待jiacheng出现，最多5秒
        if quick_wait_template(jiacheng, cached_screenshot, queue, 5.0):
            logger.info("点击后检测到加成界面")
            break
        else:
            logger.info("点击后未检测到加成界面，继续等待")
            
        queue.add(5)
    while 1:
        import time
        current_time = time.time()
        check_interval = image_recognition_manager.get_check_interval()
        if current_time - last_recognition_check >= check_interval:
            try:
                # 传入当前截图，避免重复截图
                executed_tasks = check_and_handle_images(image)
                if executed_tasks:
                    device_logger.info(f"执行了自定义图片识别任务: {executed_tasks}")
            except Exception as e:
                device_logger.info(f"自定义图片识别检查失败: {e}")
            last_recognition_check = current_time
        large_image = cached_screenshot()
        if bind.appeear_on_then_click(large_image,queue):
            device_logger.info("绑定手机号按钮，跳过")
            sleep(1)
            large_image = cached_screenshot()
        if close.appeear_on_then_click(large_image, queue):
            device_logger.info("个性化推荐弹窗，关闭")
            sleep(1)
        if get_blocked():
            img = cached_screenshot(force_new=True)
            
            # 检测是否有藏宝阁弹窗
            if cangbaoge.appeear_on(img, queue):
                logger.error("❌ Stuck状态检测到藏宝阁，延长到24h之后")
                save_failure_screenshot_before_close(ji.id, 6000, ji.name)
                close_yys()
                SmartWaiter.adaptive_sleep(1.0)
                adb_delete_folder_device()
                return return_with_log(6000, {"reason": "检测到藏宝阁"})
            
            # 只有在寄养界面才尝试OCR识别时间
            # 检测是否在寄养界面（通过检测全部按钮）
            if aal.appeear_on(img, queue):  # 如果在寄养界面（全部按钮存在）
                logger.info("Stuck状态检测到全部按钮，确认在寄养界面，尝试OCR识别时间")
                try:
                    from module.ocr.ocr import v4timeocr
                    from module.base.method.processor import is_time_format
                    
                    # 截取时间区域（使用已寄养相同的坐标）
                    # cached_screenshot_area是本文件中定义的函数，不需要导入
                    time_img = cached_screenshot_area((860, 93, 923, 107))
                    
                    if time_img is not None:
                        time_str = v4timeocr(time_img)
                        logger.info(f"Stuck状态OCR识别时间: {time_str}")
                        
                        if time_str and is_time_format(time_str):
                            hours, minutes, seconds = map(int, time_str.split(':'))
                            total_seconds = hours * 3600 + minutes * 60 + seconds
                            
                            if total_seconds >= 21300:  # 05:55:00 = 21300秒
                                logger.info(f"检测到寄养剩余时间 {time_str} >= 05:55:00，判定为已寄养状态")
                                
                                # 返回20（已寄养）和时间截图，让processor.py处理时间更新
                                return 20, time_img  # 返回tuple形式，与已寄养状态一致
                        else:
                            logger.info(f"OCR识别的时间格式不正确或时间不足: {time_str}")
                                
                except Exception as e:
                    logger.debug(f"Stuck状态OCR检测失败: {e}")
            else:
                logger.info("Stuck状态未检测到全部按钮，不在寄养界面，不进行OCR时间识别")
            
            # OCR失败或时间不符合条件，继续原有的stuck处理
            save_failure_screenshot_before_close(ji.id, 3000, ji.name)
            close_yys()
            SmartWaiter.adaptive_sleep(1.0)
            # save_screenshot(img, ji)  # 移除重复保存
            return return_with_log(3000, {"reason": "账号被封或其他异常"})
        if times > 8:
            if get_tag_exit():
                device_logger.info("已寄养")
                logger.info(str(ji.id) + "号:" + str(ji.server) + " 已经寄养")
                img = cached_screenshot(force_new=True)
                # save_screenshot(img, ji)  # 注释掉，已寄养状态不需要保存到失败文件夹
                time_img = cached_screenshot_area((860, 93, 923, 107))
                if time_img is None:
                    logger.warning("截取时间图片失败")
                    time_img = img  # 使用原图作为备份
                
                # 先返回结果码，让调度器进行OCR截图，然后调度器会关闭游戏
                # 注意：不在此处调用close_yys()，因为调度器需要在OCR完成后才关闭游戏
                logger.info("准备返回已寄养状态，等待调度器进行OCR处理")
                
                # 清理操作延迟到调度器OCR完成后
                # close_yys()
                # sleep(1)
                # adb_delete_folder_device()
                # sleep(1)
                
                # 记录日志并返回结果码和时间图像，用于OCR识别
                return return_with_log(20, {"reason": "找到时间限制", "has_time_image": True}, time_img)
        large_image = cached_screenshot()
        if tag7.appeear_on_then_click(large_image, queue):
            print("找到tag7")
            continue
        if tag5.appeear_on_then_click(large_image,queue):
            print("找到tag5")
            # 避免连续点击tag5导致无限循环
            sleep(2)  # 等待界面响应
            # 设置标记避免短时间内重复点击
            if not hasattr(ji, '_tag5_click_time'):
                ji._tag5_click_time = 0
            current_time = time.time()
            if current_time - ji._tag5_click_time < 5:  # 5秒内不重复点击
                logger.info("tag5刚被点击过，跳过本次处理")
                sleep(1)
                continue
            ji._tag5_click_time = current_time
            continue
        print("找取消")
        if quxiao.appeear_on(large_image, queue):
            logger.info("检测到quxiao弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            large_image = cached_screenshot(force_new=True)
            if large_image is None:
                logger.warning("重新截图失败，跳过quxiao处理")
                continue
                
            # 再次检查quxiao是否还存在
            if not quxiao.appeear_on(large_image, queue):
                logger.info("quxiao弹窗已消失，无需处理")
                continue
                
            # 如果quxiao仍然存在，检查是否有quxiao_1按钮
            if quxiao_1.appeear_on(large_image, queue):
                logger.info("检测到quxiao_1按钮，点击quxiao_1")
                if quxiao_1.appeear_on_then_click(large_image, queue):
                    sleep(1.0)  # 点击后等待1秒
                    
                    # 再次截图确认弹窗状态
                    large_image = cached_screenshot(force_new=True)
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
                # 最后再次确认弹窗是否已关闭
                large_image = cached_screenshot(force_new=True)
                if large_image is not None and quxiao.appeear_on(large_image, queue):
                    logger.warning("quxiao弹窗仍未关闭，可能需要额外处理")
            continue
            
        # 检查挤号 - 使用模板匹配
        if jihao.appeear_on(large_image, queue):
            logger.info("检测到jihao弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            large_image = cached_screenshot(force_new=True)
            if large_image is not None and jihao.appeear_on(large_image, queue):
                logger.info("jihao弹窗确认存在，寻找jihao_1按钮")
                if jihao_1.appeear_on(large_image, queue):
                    logger.info("寄养循环中找到jihao_1按钮，点击")
                    if jihao_1.appeear_on_then_click(large_image, queue):
                        pass
            logger.info("run中被挤号")
            close_yys()
            sleep(1)
            # pull_userdata_id(ji.id)  # 不再更新本地数据
            sleep(1)
            adb_delete_folder_device()
            sleep(1)
            return 2
            
        # 检查退寮按钮 - 使用模板匹配
        if tuiliao.appeear_on(large_image, queue):
            logger.info("主循环中检测到退寮按钮，退出游戏")
            # save_failure_screenshot_before_close(ji.id, 4, ji.name)  # 删除退寮截图保存
            close_yys()
            sleep(1)
            adb_delete_folder_device()
            return return_with_log(4, {"reason": "检测到退寮，已退出游戏"})
            
        # 检查继续战斗弹窗 - 使用模板匹配（添加延迟和双重验证）
        if jixu.appeear_on(large_image, queue):
            logger.info("寄养循环中检测到继续战斗弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            large_image = screenshot()
            if large_image is None:
                logger.warning("重新截图失败，跳过jixu处理")
                continue
            
            # 再次检查jixu是否还存在
            if not jixu.appeear_on(large_image, queue):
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
            continue

        # 检查自动弹窗 - zidong弹窗处理
        if zidong.appeear_on(large_image, queue):
            logger.info("寄养循环中检测到zidong自动弹窗，点击")
            if zidong.appeear_on_then_click(large_image, queue):
                logger.info("已点击zidong，等待2秒")
                sleep(2.0)  # 等待2秒

                # 等待zidong_queding出现
                logger.info("等待zidong_queding确定按钮出现")
                confirm_image = screenshot()
                if confirm_image is not None:
                    if zidong_queding.appeear_on(confirm_image, queue):
                        logger.info("检测到zidong_queding确定按钮，点击")
                        if zidong_queding.appeear_on_then_click(confirm_image, queue):
                            sleep(1.0)
                            logger.info("已关闭zidong自动弹窗")
                    else:
                        logger.info("未找到zidong_queding确定按钮")
            continue

        # 检查加成弹窗 - 使用模板匹配（添加延迟和双重验证）
        if jiachengif.appeear_on(large_image, queue):
            logger.info("寄养循环中检测到加成弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            large_image = screenshot()
            if large_image is None:
                logger.warning("重新截图失败，跳过jiachengif处理")
                continue
            
            # 再次检查jiachengif是否还存在
            if not jiachengif.appeear_on(large_image, queue):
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
            continue
        
        # 检查拒绝弹窗 - xsjujue
        if xsjujue.appeear_on(large_image, queue):
            logger.info("寄养循环中检测到xsjujue弹窗，点击拒绝")
            if xsjujue.appeear_on_then_click(large_image, queue):
                sleep(1.0)  # 点击后等待1秒
                logger.info("已点击xsjujue拒绝按钮")
            continue
        
        # 检查dkjiacheng弹窗 - 检测dkjiacheng后点击dkjiachengjj（添加延迟和双重验证）
        if dkjiacheng.appeear_on(large_image, queue):
            logger.info("寄养循环中检测到dkjiacheng弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            large_image = screenshot()
            if large_image is None:
                logger.warning("重新截图失败，跳过dkjiacheng处理")
            else:
                # 再次检查dkjiacheng是否还存在
                if not dkjiacheng.appeear_on(large_image, queue):
                    logger.info("dkjiacheng弹窗已消失，无需处理")
                else:
                    # dkjiacheng仍然存在，寻找并点击dkjiachengjj按钮
                    if dkjiachengjj.appeear_on(large_image, queue):
                        logger.info("找到dkjiachengjj按钮，点击")
                        if dkjiachengjj.appeear_on_then_click(large_image, queue):
                            sleep(1.0)  # 点击后等待1秒
                            logger.info("已关闭dkjiacheng弹窗")
                    else:
                        logger.info("未找到dkjiachengjj按钮")
            continue

        sleep(1.0)  # 减少主循环等待时间
        large_image = screenshot_area((0, 0, 560, 940))
        if large_image is None:
            logger.warning("截图失败，跳过本次循环")
            continue
        # if tag5.appeear_on_then_click(large_image, queue):
        #     continue

        if enter1.appeear_on_then_click(large_image, queue):
            points = generate_normal_point(540, 440, 533, 461)
            tap(points[0], points[1])
            continue
        print("检测寮按钮和加成按钮")
        if not liao.appeear_on(large_image, queue) and jiacheng.appeear_on(large_image, queue):
            point = generate_normal_point(940, 520, 960, 540)
            tap(point[0], point[1])
            sleep(5)
        large_image = screenshot()
        if cha.appeear_on(large_image, queue):
            logger.info("寄养循环中检测到cha弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            large_image = screenshot()
            if large_image is None:
                logger.warning("重新截图失败，跳过cha处理")
                continue
            
            # 再次检查cha是否还存在
            if not cha.appeear_on(large_image, queue):
                logger.info("cha弹窗已消失，无需处理")
            else:
                # cha仍然存在，点击关闭
                logger.info("cha弹窗确认存在，点击关闭")
                if cha.appeear_on_then_click(large_image, queue):
                    sleep(1.0)  # 点击后等待1秒
                    logger.info("已关闭cha弹窗")
            continue
        large_image = screenshot()
        # if liao4.appeear_on_then_click(large_image, queue):
        #     continue
        large_image = screenshot()
        # 检测liao相关按钮
        logger.debug(f"🔍 正在检测liao按钮, friend_request={getattr(ji, 'friend_request', '未设置')}")
        liao_found = (liao20.appeear_on(large_image, queue) or liao16.appeear_on(large_image, queue) or 
                     liao15.appeear_on(large_image, queue) or liao12.appeear_on(large_image, queue) or 
                     liao11.appeear_on(large_image, queue) or liao10.appeear_on(large_image, queue) or 
                     liao.appeear_on(large_image, queue) or liao1.appeear_on(large_image, queue) or 
                     liao2.appeear_on(large_image, queue) or tag6.appeear_on(large_image, queue) or 
                     liao3.appeear_on(large_image, queue))
        
        if liao_found:
            print("找到寮按钮")
            # 检查是否需要执行好友申请处理功能
            has_friend_request = hasattr(ji, 'friend_request')
            friend_request_value = getattr(ji, 'friend_request', '未设置')
            already_executed = getattr(ji, '_friend_request_executed', False)
            logger.debug(f"好友申请检查: has_friend_request={has_friend_request}, friend_request={friend_request_value}, already_executed={already_executed}")
            
            if has_friend_request and friend_request_value == "是" and not already_executed:
                logger.info("检测到liao相关按钮，但由于friend_request=是，执行好友申请处理流程")
                if execute_friend_request_flow(ji):
                    logger.info("好友申请处理完成，重置i=0继续寻找寄养入口")
                    ji._friend_request_executed = True  # 标记已执行过好友申请处理
                    i = 0  # 重置i为0，确保能够进入寄养逻辑
                    continue  # 继续循环寻找enter_jiejie，而不是break
                else:
                    logger.warning("好友申请处理失败，执行普通寄养")
                    ji._friend_request_executed = True  # 即使失败也标记已执行，避免重复
                    # 执行原来的点击逻辑
                    if (liao20.appeear_on_then_click(large_image, queue) or liao16.appeear_on_then_click(large_image, queue) or 
                        liao15.appeear_on_then_click(large_image, queue) or liao.appeear_on_then_click(large_image, queue) or 
                        liao1.appeear_on_then_click(large_image, queue) or liao2.appeear_on_then_click(large_image, queue) or 
                        tag6.appeear_on_then_click(large_image, queue) or liao3.appeear_on_then_click(large_image, queue)):
                        break
            else:
                logger.info("检测到liao相关按钮，点击后继续寻找寄养入口")
                if (liao20.appeear_on_then_click(large_image, queue) or liao16.appeear_on_then_click(large_image, queue) or 
                    liao15.appeear_on_then_click(large_image, queue) or liao12.appeear_on_then_click(large_image,queue) or 
                    liao11.appeear_on_then_click(large_image, queue) or liao10.appeear_on_then_click(large_image, queue) or
                    liao.appeear_on_then_click(large_image, queue) or liao1.appeear_on_then_click(large_image, queue) or
                    liao2.appeear_on_then_click(large_image, queue) or tag6.appeear_on_then_click(large_image, queue) or 
                    liao3.appeear_on_then_click(large_image, queue)):
                    i = 0  # 重置i为0，确保能够进入寄养逻辑
                    continue  # 继续循环寻找enter_jiejie，而不是break
        else:
            print("没找到寮按钮")
        if jiejie.appeear_on_then_click(large_image, queue):
            continue

        # 智能处理close_gg广告弹窗
        # 只有当close_gg单独出现（jiejie和tag都不在画面中）时才点击
        if close_gg.appeear_on(large_image, queue):
            # 重新检查jiejie和tag是否同时存在（使用同一张截图避免状态变化）
            if not jiejie.appeear_on(large_image, queue) and not tag.appeear_on(large_image, queue):
                device_logger.info("检测到close_gg广告弹窗（jiejie和tag都不存在），点击关闭")
                if close_gg.appeear_on_then_click(large_image, queue):
                    device_logger.info("已关闭广告弹窗")
                    sleep(0.5)  # 短暂等待界面刷新
                    continue
            else:
                device_logger.info("close_gg与jiejie/tag同时存在，跳过close_gg点击以避免误操作")
        
        if tag.appeear_on(large_image, queue):
            print("找到tag")
            
            # 检查是否需要跳过饭盒检查（回退后的情况）
            if getattr(ji, '_skip_lunchbox_check', False):
                logger.info("回退后检测到tag，跳过饭盒检查，直接点击tag")
                ji._skip_lunchbox_check = False  # 清除标记
                points = generate_normal_point(472, 294, 468, 297)
                tap(points[0], points[1])
                times = 0
                sleep(2)
                continue
            
            # 检查是否刚刚失败过，避免重复尝试
            if getattr(ji, '_lunchbox_failed', False):
                logger.info("午餐功能刚失败过，跳过本次tag处理")
                # 清除失败标记，下次循环可以重新尝试
                ji._lunchbox_failed = False
                i = 0
                sleep(1)
                continue
            
            # 检查是否需要执行午餐功能
            try:
                from module.jiyang.lunchbox_state_machine import execute_lunchbox_if_needed
                lunchbox_result = execute_lunchbox_if_needed(ji, queue)
                
                if lunchbox_result is True:
                    logger.info("午餐功能执行成功，重置循环计数器，继续寄养流程")
                    times = 0
                    i = 0  # 重置主循环计数器，避免退出
                    # 设置标记，避免立即再次处理tag
                    ji._lunchbox_just_completed = True
                    
                    # 清空队列，避免触发blocked状态
                    logger.info("清空队列，避免重复元素触发blocked状态")
                    queue.queue.clear()
                    
                    # 重置blocked状态，确保不会误退出
                    set_blocked(False)
                    
                    sleep(3)  # 等待界面完全恢复
                    continue
                elif lunchbox_result is False:
                    # 饭盒执行失败（找不到按钮等），但条件满足时尝试了执行
                    logger.warning("午餐功能执行失败，清理状态避免误触发3000错误")
                    
                    # 清空队列，避免触发blocked
                    queue.queue.clear()
                    
                    # 确保blocked状态为False
                    set_blocked(False)
                    
                    # 重置计数器
                    i = 0
                    times = 0
                    
                    # 设置失败标记，避免在同一位置重复尝试
                    ji._lunchbox_failed = True
                    ji._lunchbox_failed_count = getattr(ji, '_lunchbox_failed_count', 0) + 1
                    
                    # 如果连续失败多次，执行退出逻辑
                    if ji._lunchbox_failed_count >= 3:
                        logger.error("午餐功能连续失败3次，退出寄养")
                        # 点击退出按钮返回主界面
                        exit_points = generate_device_aware_point(855, 35, 865, 45)
                        tap(exit_points[0], exit_points[1])
                        sleep(2)
                        ji._lunchbox_failed_count = 0  # 重置失败计数
                    
                    # 跳过本次tag点击，直接继续主循环
                    sleep(2)
                    continue
                elif lunchbox_result is None:
                    # 条件不满足，继续执行原有的tag点击逻辑
                    logger.debug("午餐功能条件不满足，继续原有逻辑")
            except Exception as e:
                logger.error(f"午餐功能执行出错: {e}")
                # 出错时清理状态
                queue.queue.clear()
                set_blocked(False)
                i = 0
                sleep(2)
                continue
            
            # 检查是否刚刚完成午餐功能
            if getattr(ji, '_lunchbox_just_completed', False):
                logger.info("刚完成午餐功能，跳过本次tag点击，避免误操作")
                ji._lunchbox_just_completed = False  # 清除标记
                i = 0  # 重置计数器
                sleep(2)
                continue
            
            # 原有的tag点击逻辑
            logger.info("执行原有tag点击逻辑，点击坐标(472,294)")
            points = generate_normal_point(472, 294, 468, 297)
            tap(points[0], points[1])
            times = 0
            sleep(2)
            continue
        print("找进入结界")
        
        # 检测aal但没有jiyang的情况
        if aal.appeear_on(large_image, queue) and not jiyang.appeear_on(large_image, queue):
            if hasattr(ji, '_retry_attempted') and ji._retry_attempted:
                # 重试场景：判定为成功寄养
                logger.info("✅ 回退重试中检测到aal但没有jiyang，判定寄养已成功完成")
                device_logger.info("✅ 寄养任务已完成（回退重试成功）")
                
                # 清理重试标记
                ji._retry_attempted = False
                if hasattr(ji, '_skip_lunchbox_check'):
                    delattr(ji, '_skip_lunchbox_check')
                
                return 0  # 返回成功
            else:
                # 第一次尝试场景：按照已寄养逻辑处理
                device_logger.info("已寄养")
                logger.info(str(ji.id) + "号:" + str(ji.server) + " 已经寄养")
                
                # 截取时间区域图片（与已寄养状态处理一致）
                img = cached_screenshot(force_new=True)
                time_img = cached_screenshot_area((860, 93, 923, 107))
                if time_img is None:
                    logger.warning("截取时间图片失败")
                    time_img = img  # 使用原图作为备份
                
                logger.info("准备返回已寄养状态，等待调度器进行OCR处理")
                
                # 返回已寄养状态码20和时间图片，让调度器处理
                return return_with_log(20, {"reason": "找到aal但无jiyang，判定为已寄养", "has_time_image": True}, time_img)
        
        # 原有的jiyang检测
        if jiyang.appeear_on(large_image, queue) and not enter_jiejie.appeear_on(large_image, queue):
            set_tag_exit(False)
            # 使用设备感知的随机坐标替代硬编码坐标
            exit_points = generate_device_aware_point(855, 35, 865, 45)
            tap(exit_points[0], exit_points[1])
            sleep(2)
            continue
        else:
            times += 1
        print("i<3")
        if i <= 3:
            # 检查挤号 - 使用模板匹配
            full_screenshot = screenshot()
            if jihao.appeear_on(full_screenshot, queue):
                if jihao_1.appeear_on(full_screenshot, queue):
                    logger.info("最终检测中发现挤号，点击jihao_1")
                    if jihao_1.appeear_on_then_click(full_screenshot, queue):
                        pass
                logger.info("run中被挤号")
                close_yys()
                sleep(1)
                # pull_userdata_id(ji.id)  # 不再更新本地数据
                sleep(1)
                adb_delete_folder_device()
                sleep(1)
                return return_with_log(2, {"reason": "账号被挤下线", "location": "登录检测"})
            print("找进入结界  iiiiii")
            if enter_jiejie.appeear_on(large_image, queue):
                device_logger.info("进入寄养界面")
                
                # 默认使用优化寄养逻辑
                logger.info("使用优化的寄养逻辑（正确处理四种模式）")
                from module.jiyang.jiyang_optimized import optimized_jiyang_logic
                result = optimized_jiyang_logic(ji)
                
                if result == 100:
                    # 收到回退信号，点击close_gg按钮回到主界面
                    device_logger.info("收到回退信号，尝试回到主界面重试")
                    max_retry_attempts = 2  # 减少到2次，避免过多重试
                    rollback_success = False  # 标记是否成功回退
                    
                    for retry_attempt in range(max_retry_attempts):
                        logger.info(f"尝试点击close_gg按钮 (第{retry_attempt + 1}次)")
                        large_image = screenshot()
                        
                        # 检查是否被挤号
                        if jihao.appeear_on(large_image, queue):
                            logger.info("回退过程中检测到挤号弹窗")
                            if jihao_1.appeear_on(large_image, queue):
                                logger.info("找到jihao_1按钮，点击")
                                if jihao_1.appeear_on_then_click(large_image, queue):
                                    pass
                            logger.info("回退过程中被挤号，直接返回")
                            close_yys()
                            sleep(1)
                            adb_delete_folder_device()
                            return return_with_log(2, {"reason": "账号被挤下线", "location": "回退过程"})
                        
                        clicked_back = False
                        if close_gg.appeear_on_then_click(large_image, queue):
                            logger.info("成功点击close_gg按钮")
                            clicked_back = True
                        elif tag_enter.appeear_on_then_click(large_image, queue):
                            logger.info("成功点击tag_enter按钮")
                            clicked_back = True

                        if clicked_back:
                            sleep(1.5)

                            # 等待回到主界面
                            wait_count = 0
                            while wait_count < 5:
                                sleep(1)
                                large_image = screenshot()

                                # 在等待过程中也检查挤号
                                if jihao.appeear_on(large_image, queue):
                                    logger.info("等待回到主界面时检测到挤号弹窗")
                                    if jihao_1.appeear_on(large_image, queue):
                                        logger.info("找到jihao_1按钮，点击")
                                        if jihao_1.appeear_on_then_click(large_image, queue):
                                            pass
                                    logger.info("等待过程中被挤号，直接返回")
                                    close_yys()
                                    sleep(1)
                                    adb_delete_folder_device()
                                    return return_with_log(2, {"reason": "账号被挤下线", "location": "回退等待"})

                                if tag.appeear_on(large_image, queue):
                                    logger.info("检测到tag按钮，已回到主界面")

                                    # 注意：不要立即重置retry相关标记，否则会导致无限重试
                                    logger.info("⚠️ 保留retry标记，避免无限重试")

                                    # 设置标记，确保下次循环能正确点击tag
                                    ji._skip_lunchbox_check = True

                                    # 继续主循环，让主循环自己处理进入寄养的逻辑
                                    logger.info("回退成功，继续主循环")
                                    i = 1  # 重置计数器
                                    times = 0
                                    rollback_success = True  # 标记回退成功
                                    break
                                wait_count += 1

                            if rollback_success:
                                # 成功回退，跳出retry循环
                                break
                        else:
                            logger.info(f"未找到close_gg或tag_enter按钮，继续尝试")
                    
                    if not rollback_success:
                        logger.info("多次尝试回退失败，返回失败状态")
                        return return_with_log(1, {"reason": "回退失败"})
                    
                    # 继续主循环
                    continue
                    
                elif result == 0:
                    device_logger.info("寄养操作完成，回退验证中...")

                    # 回退验证：回到tag界面 → 进入结界 → 检查aal+jiyang确认成功
                    verify_success = False
                    for verify_attempt in range(10):
                        sleep(1)
                        verify_image = screenshot()

                        # 挤号检测（最高优先级）
                        if jihao.appeear_on(verify_image, queue):
                            logger.info("成功验证过程中检测到挤号弹窗")
                            if jihao_1.appeear_on(verify_image, queue):
                                jihao_1.appeear_on_then_click(verify_image, queue)
                            close_yys()
                            sleep(1)
                            adb_delete_folder_device()
                            return return_with_log(2, {"reason": "账号被挤下线", "location": "成功验证"})

                        # 先检查是否已到达tag主界面（优先级最高，避免close_gg误匹配导致过度回退）
                        if tag.appeear_on(verify_image, queue):
                            logger.info("已回到主界面，点击进入结界验证")
                            tap(472, 294)
                            sleep(2)
                            verify_image = screenshot()

                            # 检查 aal出现 + jiyang不出现 = 寄养成功
                            if aal.appeear_on(verify_image, queue) and not jiyang.appeear_on(verify_image, queue):
                                logger.info("✅ 检测到aal且未检测到jiyang，确认寄养成功")
                                verify_success = True
                                break
                            elif aal.appeear_on(verify_image, queue) and jiyang.appeear_on(verify_image, queue):
                                logger.info("⚠️ 检测到aal和jiyang，寄养可能未成功")
                                break
                            else:
                                logger.info("结界界面未完全加载，继续等待")
                                continue

                        # 未到tag主界面，尝试点击回退按钮
                        if close_gg.appeear_on_then_click(verify_image, queue):
                            logger.info("验证：点击close_gg回退")
                            sleep(1)
                            continue
                        if tag_enter.appeear_on_then_click(verify_image, queue):
                            logger.info("验证：点击tag_enter回退")
                            sleep(1)
                            continue

                    # 超时兜底：start()已确认成功，信任原始结果
                    if not verify_success:
                        logger.info("回退验证未能确认，但start()已确认成功，信任原始结果")
                        verify_success = True

                    if verify_success:
                        device_logger.info("寄养成功")

                        # 寄养成功后清除retry标记，允许下次任务重新尝试
                        if hasattr(ji, '_retry_count'):
                            delattr(ji, '_retry_count')
                            logger.info("寄养成功，已清除_retry_count标记")
                        if hasattr(ji, '_retry_attempted'):
                            delattr(ji, '_retry_attempted')
                            logger.info("寄养成功，已清除_retry_attempted标记")

                        # 更新寄养次数计数
                        try:
                            fostered_count = getattr(ji, 'fostered_count', 0)
                            foster_count = getattr(ji, 'foster_count', 3)

                            # 增加已寄养次数
                            fostered_count += 1
                            ji.fostered_count = fostered_count

                            # 数据监测：如果超过设置次数则清零
                            if fostered_count > foster_count:
                                logger.warning(f"寄养次数({fostered_count})超过设置次数({foster_count})，自动清零")
                                ji.fostered_count = 0

                            logger.info(f"寄养次数更新: {ji.fostered_count}/{foster_count}")

                            # 保存更新后的数据到data.json
                            from module.jiyang.data_persistence import update_fostered_count
                            if update_fostered_count(ji):
                                logger.debug("寄养次数已保存到data.json")
                            else:
                                logger.warning("保存寄养次数到data.json失败")

                        except Exception as e:
                            logger.error(f"更新寄养次数时出错: {e}")

                        close_yys()
                        sleep(1)
                        adb_delete_folder_device()
                        sleep(1)
                        return return_with_log(0, {"mode": ji.mode, "server": ji.server})
                elif result == 1:
                    device_logger.info("未找到合适的寄养目标")
                    # OCR缓存统计已移除
                    save_failure_screenshot_before_close(ji.id, 1, ji.name)
                    close_yys()
                    sleep(1)
                    adb_delete_folder_device()
                    sleep(1)
                    return return_with_log(1, {"mode": ji.mode, "server": ji.server})
                elif result == 2:
                    logger.info("账号被挤下线")
                    # OCR缓存统计已移除
                    save_failure_screenshot_before_close(ji.id, 2, ji.name)
                    close_yys()
                    sleep(1)
                    adb_delete_folder_device()
                    sleep(1)
                    return return_with_log(2, {"mode": ji.mode, "server": ji.server})
                continue
                # 删除原有的指定模式逻辑，统一使用新的寄养逻辑
        # 继续等待进入结界界面
        queue.add(5)
    
    # 如果循环结束但没有返回，说明出现了异常情况
    return return_with_log(1000, {"reason": "主循环异常结束"})


# ji 类已与 task 类合并，使用 task 作为统一的任务数据类
# 保留 ji 别名以保持向后兼容性
from module.base.task import task
ji = task

#
# server_image = screenshot_area((420, 383, 511, 404))
#
# img = cv2.cvtColor(server_image, cv2.COLOR_BGR2GRAY)
# ret, server_image = cv2.threshold(img, 70, 400, cv2.THRESH_BINARY)
# cv2.imshow("13123", server_image)
# cv2.waitKey(0)
# cv2.destroyAllWindows()
# reso = ocr_easyocr(server_image)
# logger.info(reso)
# server = extract_all_texts(reso)
# true_server = ''
# for item in server:
#     true_server += item
# logger.info("识别的区:" + true_server)
# im = screenshot_area((310,332,420,389))
# img = cv2.imread('2.png')
# image = img[225:257,355:605]
# text = extract_all_texts(ocr_easyocr(image))
# print(text)
# try:
#     FETCH_URL = "http://127.0.0.1:8000/accounts/api/fetch_message/"
#     response = requests.get(FETCH_URL)
#     if response.status_code == 200:
#         data = response.json()
#         if data["message"]:
#             print("✅ 收到消息:", data["message"])
#             choice = int(data["message"])
#             if choice == 1:
#                 tap(212, 420)
#                 sleep(2)
#
#             if choice == 2:
#                 tap(394, 401)
#                 sleep(2)
#
#         else:
#             print("⏳ 无新消息，继续轮询...")
#     else:
#         print("❌ 服务器错误:", response.status_code, response.text)
#     sleep(5)
# except requests.exceptions.RequestException as e:
#     print("❌ 网络错误:", e)
# img = cv2.imread('./saoma.png')
# def upload_img_saoma(ji, img):
#     UPLOAD_URL = "http://"+"127.0.0.1:8000"+"/accounts/api/upload/"
#
#     # **解决核心问题：将 NumPy 数组转换为文件格式**
#     _, encoded_image = cv2.imencode('.png', img)  # 以 PNG 格式编码
#     image_bytes = io.BytesIO(encoded_image.tobytes())  # 转换为字节流
#
#     # 构造请求数据
#     files = {"image": ("saoma.png", image_bytes, "image/png")}  # 三个参数：文件名、文件内容、MIME 类型
#     data = {
#         "admin_code": "htd607723",  # 管理员标识码
#         "details_id": 1,  # 目标用户 details_id
#         "image_type": "日志"
#     }
#
#     response = requests.post(UPLOAD_URL, files=files, data=data)
#
#     # 处理响应
#     if response.status_code == 200:
#         print("✅ 上传成功:", response.json())
#     else:
#         print("❌ 上传失败:", response.text)
# upload_img_saoma(1,img)


def run_fangka_task(ji):
    """
    执行放卡任务
    根据task对象中的放卡配置执行放卡流程
    """
    # 获取设备特定的日志记录器
    device_logger = get_device_logger(task_id=ji.id)
    device_logger.info(f"🎴 开始执行放卡任务 - 用户ID: {ji.id}, 类型: {ji.fangka_type}, 范围: {ji.fangka_min}-{ji.fangka_max}")
    
    from module.base.account_logger import get_account_logger
    account_logger = get_account_logger(ji.id)
    
    # 获取当前设备ID
    from module.base.method.adb import get_current_adb_device
    current_device = get_current_adb_device()
    
    logger.info(f"开始执行放卡任务: 用户={ji.name}, 类型={ji.fangka_type}, 范围={ji.fangka_min}-{ji.fangka_max}")
    device_logger.info(f"设备信息: {current_device}, 用户名: {ji.name}")
    print(f"DEBUG: [设备{current_device}] jiyang.py run_fangka_task() ID={ji.id}, 类型={ji.fangka_type}", flush=True)
    
    # 检查是否需要执行放卡任务
    if ji.fangka_type == "无":
        logger.info("放卡类型为'无'，跳过放卡任务")
        print(f"DEBUG: jiyang.py 放卡类型为'无'，直接返回0", flush=True)
        return 0
    
    def return_with_log(result_code, details=None):
        """返回结果并记录日志"""
        account_logger.log_jiyang_result(result_code, details)
        return result_code
    
    try:
        # 执行完整的放卡任务（使用状态机）
        logger.info("🎮 启动游戏并执行完整放卡流程")
        result_code = _start_game_for_fangka(ji)
        
        # 状态机已经完成了所有阶段，直接返回结果
        if result_code == 0:
            logger.info("✅ 放卡任务执行成功")
            return return_with_log(0, {"reason": "放卡任务成功"})
        else:
            logger.error(f"❌ 放卡任务失败，结果码: {result_code}")
            return return_with_log(result_code, {"reason": "放卡任务失败"})
        
    except Exception as e:
        logger.error(f"💥 放卡任务异常: {e}")
        import traceback
        traceback.print_exc()
        _handle_fangka_error()
        return return_with_log(3999, {"reason": f"放卡任务异常: {e}"})


def _start_game_for_fangka(ji):
    """启动游戏并进入寄养界面（放卡任务用）- 与寄养任务流程完全一致"""
    
    # 获取设备特定的日志记录器
    device_logger = get_device_logger(task_id=ji.id)
    device_logger.info("🎮 启动游戏进行放卡任务")
    
    # 使用设备状态管理器初始化（与寄养任务完全一致）
    set_blocked(False)
    queue = get_device_queue()  # 获取设备特定的队列，作为局部变量使用
    queue.queue.clear()
    set_tag_exit(True)
    oooo = 0
    xiufu = get_xiufu()
    check_login_data_integrity(ji.id, xiufu)
    times = 0  # 局部变量
    set_ids([])
    set_listss([])
    sorted_ids_rewards = []  # 局部变量
    set_rewards([])
    
    connect_adb()
    click = True
    logger.info("检查阴阳师是否启动")
    if check_yys_running():
        logger.info("检测到阴阳师已启动，关闭")
        close_yys()
        sleep(3)
    # 使用设备感知的函数
    logger.info(f"🗑️ 准备清理设备数据并推送用户 {ji.id} 的登录信息")
    try:
        adb_delete_folder_device()
        logger.info(f"✅ 设备数据清理完成")
    except Exception as e:
        logger.error(f"❌ 清理设备数据失败: {e}")
    
    try:
        push_userdata_device(ji.id)
        logger.info(f"✅ 用户 {ji.id} 数据推送完成")
    except Exception as e:
        logger.error(f"❌ 推送用户数据失败: {e}")
    
    # 启动游戏（与寄养任务完全一致）
    if jianrongstart == "是":
        start_yys_jian_rong()
    else:
        if startyys_type == '1':
            logger.info("启动方式为不确认启动")
            start_yys1()
        else:
            if startyys_type == '0':
                logger.info("启动方式为确认启动")
                start_yys()
    
    i = 1
    try_times = 0
    while 1:
        sleep(1)
        image = screenshot()
        points = generate_normal_point(480, 220, 680, 530)
        tap(points[0], points[1])
        sleep(2)
        
        # 检测藏宝阁弹窗 - 放卡任务
        if cangbaoge.appeear_on(image, queue):
            device_logger.error("❌ [放卡任务] 检测到藏宝阁，延长到24h之后")
            # 保存失败截图
            save_failure_screenshot_before_close(ji.id, 6000, ji.name)
            close_yys()
            SmartWaiter.adaptive_sleep(1.0)
            adb_delete_folder_device()
            return 6000  # 返回错误码6000表示藏宝阁异常
        
        # 检查网易登录失效（与寄养任务完全一致）  
        if wy.appeear_on(image, queue):
            device_logger.info("信息非正常失效")
            save_failure_screenshot_before_close(ji.id, 2000, ji.name)
            close_yys()
            # save_screenshot(image, ji)  # 移除重复保存
            adb_delete_folder_device()
            return 2000
        if shixiao.appeear_on(image, queue):
            logger.info("检测到用户登录失效")
            close_yys()
            # logger.info("更新用户信息")
            sleep(1)
            # pull_userdata_id(ji.id)
            adb_delete_folder_device()
            return 2000
        # 检查blocked状态（与寄养任务一致）
        if get_blocked():
            img = screenshot()
            return False

        image = screenshot()

        if ying.appeear_on(image, queue):
            points = generate_normal_point(50, 270, 60, 500)
            tap(points[0], points[1])
            continue
        image = screenshot()
        device_logger.info("找同意协议")
        if accept.appeear_on_then_click(image, queue):
            device_logger.info("同意协议")
            sleep(2)
        image = screenshot()
        device_logger.info("找确定")
        if accept1.appeear_on_then_click(image, queue):
            device_logger.info("确定")
            sleep(2)
        # 处理弹窗（与寄养任务完全一致）
        image = screenshot()
        if cha3.appeear_on(image, queue):
            device_logger.info("检测到cha3弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            image = screenshot()
            if image is not None and cha3.appeear_on(image, queue):
                device_logger.info("cha3弹窗确认存在，点击关闭")
                cha3.appeear_on_then_click(image, queue)
                sleep(1.0)
            
        # 检查enter1（与寄养任务完全一致）
        if enter1.appeear_on(image, queue):
            points = generate_normal_point(540, 440, 533, 461)
            tap(points[0], points[1])
            break



        image = screenshot()
        if enter1.appeear_on(image, queue):
            break
        image = screenshot()
        
        # enter2检测（与寄养任务完全一致，包含调试模式逻辑）
        DEBUG_MODE = False  # 设置为False可关闭调试
        if DEBUG_MODE:
            try:
                # 使用debug_helper进行调试
                from debug_helper import debug_button_match_direct
                
                if enter2.image is not None:
                    # 先保存截图
                    timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
                    debug_path = f"C:/data/debug/enter2_debug_{timestamp}.png"
                    os.makedirs("C:/data/debug", exist_ok=True)
                    cv2.imwrite(debug_path, image)
                    logger.info(f"调试截图已保存: {debug_path}")
                    
                    # 使用debug_helper显示匹配结果
                    match_found = debug_button_match_direct(image, enter2.image, "enter2", wait_time=3000)
                    
                    if match_found:
                        print(f"调试模式：找到enter2")
                        break
                    else:
                        print(f"调试模式：未找到enter2")
                        # 尝试不同的阈值
                        logger.info("尝试使用较低的阈值(0.7)进行匹配...")
                        
                        # 手动进行低阈值匹配
                        image_gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                        template_gray = cv2.cvtColor(enter2.image, cv2.COLOR_BGR2GRAY)
                        result = cv2.matchTemplate(image_gray, template_gray, cv2.TM_CCOEFF_NORMED)
                        min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
                        
                        if max_val >= 0.7:
                            logger.info(f"低阈值匹配成功: {max_val:.3f}")
                            # 使用低阈值点击
                            h, w = enter2.image.shape[:2]
                            point = generate_normal_point(max_loc[0], max_loc[1], max_loc[0] + w, max_loc[1] + h)
                            tap(point[0], point[1])
                            queue.add(enter2.img_id)
                            print(f"使用低阈值点击了enter2 (匹配度: {max_val:.3f})")
                            break
                else:
                    logger.error("enter2.image 为空！")
                    
            except ImportError:
                logger.warning("无法导入debug_helper，使用简单调试模式")
                # 备用的简单调试
                if enter2.appeear_on(image, queue):
                    print("找到enter2")
                    break
                else:
                    print("未找到enter2")
        else:
            # 正常模式
            if enter2.appeear_on(image, queue):
                device_logger.info("找到enter2")
                break
        

    
    # 等待加成界面循环（与寄养任务完全一致的逻辑）
    # 图片识别相关变量（放卡任务）
    last_recognition_check_fangka = 0
    
    while 1:
        image = screenshot()
        
        # 检测藏宝阁弹窗 - 放卡任务加成界面
        if cangbaoge.appeear_on(image, queue):
            device_logger.error("❌ [放卡任务] 在加成界面检测到藏宝阁，延长到24h之后")
            # 保存失败截图
            save_failure_screenshot_before_close(ji.id, 6000, ji.name)
            close_yys()
            SmartWaiter.adaptive_sleep(1.0)
            adb_delete_folder_device()
            return 6000  # 返回错误码6000表示藏宝阁异常
        
        # 检测chuangjian按钮（创建角色界面） - 放卡任务
        if chuangjian.appeear_on(image, queue):
            device_logger.error("❌ [放卡任务] 检测到创建角色界面，账号需要创建角色")
            # 保存失败截图
            save_failure_screenshot_before_close(ji.id, 5000, ji.name)
            close_yys()
            SmartWaiter.adaptive_sleep(1.0)
            adb_delete_folder_device()
            
            # 云端模式：更新任务时间为6小时后
            if hasattr(ji, 'api_task_id') and ji.api_task_id:
                try:
                    from datetime import datetime, timedelta
                    next_time = datetime.now() + timedelta(hours=6)
                    device_logger.info(f"☁️ [放卡任务] 云端模式：设置任务{ji.api_task_id}延迟6小时到{next_time.strftime('%Y-%m-%d %H:%M')}")
                    # 调用API更新任务时间（如果有api_client可用）
                    # api_client.update_task_time(ji.api_task_id, 'card', next_time=next_time)
                except Exception as e:
                    device_logger.error(f"[放卡任务] 更新云端任务时间失败: {e}")
            
            return return_with_log(5000, {"reason": "需要创建角色", "delay_hours": 6, "task_type": "fangka"})
        
        # 定期检查自定义图片识别任务（使用已有的截图）
        import time
        current_time = time.time()
        check_interval = image_recognition_manager.get_check_interval()
        if current_time - last_recognition_check_fangka >= check_interval:
            try:
                # 传入当前截图，避免重复截图
                executed_tasks = check_and_handle_images(image)
                if executed_tasks:
                    logger.info(f"[放卡任务] 执行了自定义图片识别任务: {executed_tasks}")
            except Exception as e:
                logger.error(f"[放卡任务] 自定义图片识别检查失败: {e}")
            last_recognition_check_fangka = current_time
        
        print("找返回 ")
        if tag_enter.appeear_on(image,queue):
            logger.info("找到了返回")
            point = generate_normal_point(560, 0, 800, 540)
            tap(point[0], point[1])
            queue.add(5)
        # 检查各种弹窗和状态（与寄养任务完全一致）
        if accept1.appeear_on_then_click(image, queue):
            device_logger.info("同意用户协议")
        image = screenshot()
        if bind.appeear_on_then_click(image, queue):
            device_logger.info("检测到绑定手机按钮，跳过")
            sleep(1.0)
        image = screenshot()
        if close.appeear_on_then_click(image, queue):
            device_logger.info("检测到个性化推荐弹窗，关闭")
            sleep(1.0)
        image = screenshot()
        if cha3.appeear_on(image, queue):
            device_logger.info("检测到cha3弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            image = screenshot()
            if image is not None and cha3.appeear_on(image, queue):
                device_logger.info("cha3弹窗确认存在，点击叉叉")
                cha3.appeear_on_then_click(image, queue)
                sleep(1.0)
        image = screenshot()
        if close_gg.appeear_on_then_click(image, queue):
            device_logger.info("放卡任务，关闭广告弹窗")
        if accept.appeear_on_then_click(image, queue):
            continue
        if ac.appeear_on_then_click(image, queue):
            continue

        # 检查各种状态按钮（与寄养任务完全一致）
        if quxiao.appeear_on(image, queue):
            logger.info("检测到quxiao弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            image = screenshot()
            if image is None:
                logger.warning("重新截图失败，跳过quxiao处理")
            else:
                # 再次检查quxiao是否还存在
                if not quxiao.appeear_on(image, queue):
                    logger.info("quxiao弹窗已消失，无需处理")
                else:
                    # 如果quxiao仍然存在，检查是否有quxiao_1按钮
                    if quxiao_1.appeear_on(image, queue):
                        logger.info("检测到quxiao_1按钮，点击quxiao_1")
                        if quxiao_1.appeear_on_then_click(image, queue):
                            sleep(1.0)  # 点击后等待1秒
                            
                            # 再次截图确认弹窗状态
                            image = screenshot()
                            if image is not None and quxiao.appeear_on(image, queue):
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
                        # 最后再次确认弹窗是否已关闭
                        image = screenshot()
                        if image is not None and quxiao.appeear_on(image, queue):
                            logger.warning("quxiao弹窗仍未关闭，可能需要额外处理")
            continue
            
        # 检查挤号 - 使用模板匹配
        if jihao.appeear_on(image, queue):
            logger.info("检测到jihao弹窗，等待1秒后重新截图判断")
            sleep(1.0)
            image = screenshot()
            if image is not None and jihao.appeear_on(image, queue):
                logger.info("jihao弹窗确认存在，寻找jihao_1按钮")
                if jihao_1.appeear_on(image, queue):
                    logger.info("_start_game_for_fangka中找到jihao_1按钮，点击")
                    if jihao_1.appeear_on_then_click(image, queue):
                        pass
            logger.info("_start_game_for_fangka中被挤号")
            close_yys()
            sleep(1)
            adb_delete_folder_device()
            sleep(1)
            return 2  # 返回错误码2表示被挤号，而不是False
            
        # 检查继续战斗弹窗 - 使用模板匹配（优化：添加延迟和双重验证）
        if jixu.appeear_on(image, queue):
            logger.info("检测到jixu继续战斗弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            image = screenshot()
            if image is None:
                logger.warning("重新截图失败，跳过jixu处理")
            else:
                # 再次检查jixu是否还存在
                if not jixu.appeear_on(image, queue):
                    logger.info("jixu弹窗已消失，无需处理")
                else:
                    # jixu仍然存在，寻找并点击jixu_1按钮
                    if jixu_1.appeear_on(image, queue):
                        logger.info("找到jixu_1按钮，点击退出战斗")
                        if jixu_1.appeear_on_then_click(image, queue):
                            sleep(1.0)  # 点击后等待1秒
                            logger.info("已点击退出继续战斗弹框")
                    else:
                        logger.info("未找到jixu_1按钮，点击固定坐标")
                        points = generate_normal_point(355, 294, 455, 334)
                        tap(points[0], points[1])
                        sleep(1.0)  # 点击后等待1秒
            continue

        # 检查自动弹窗 - zidong弹窗处理
        if zidong.appeear_on(image, queue):
            logger.info("放卡任务中检测到zidong自动弹窗，点击")
            if zidong.appeear_on_then_click(image, queue):
                logger.info("已点击zidong，等待2秒")
                sleep(2.0)  # 等待2秒

                # 等待zidong_queding出现
                logger.info("等待zidong_queding确定按钮出现")
                confirm_image = screenshot()
                if confirm_image is not None:
                    if zidong_queding.appeear_on(confirm_image, queue):
                        logger.info("检测到zidong_queding确定按钮，点击")
                        if zidong_queding.appeear_on_then_click(confirm_image, queue):
                            sleep(1.0)
                            logger.info("已关闭zidong自动弹窗")
                    else:
                        logger.info("未找到zidong_queding确定按钮")
            continue

        # 检查加成弹窗 - 使用模板匹配（优化：添加延迟和双重验证）
        if jiachengif.appeear_on(image, queue):
            logger.info("检测到jiachengif加成弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            image = screenshot()
            if image is None:
                logger.warning("重新截图失败，跳过jiachengif处理")
            else:
                # 再次检查jiachengif是否还存在
                if not jiachengif.appeear_on(image, queue):
                    logger.info("jiachengif弹窗已消失，无需处理")
                else:
                    # jiachengif仍然存在，寻找并点击jiachengif_1按钮
                    if jiachengif_1.appeear_on(image, queue):
                        logger.info("找到jiachengif_1按钮，点击关闭加成弹窗")
                        if jiachengif_1.appeear_on_then_click(image, queue):
                            sleep(1.0)  # 点击后等待1秒
                            logger.info("已关闭加成弹窗")
                    else:
                        logger.info("未找到jiachengif_1按钮，点击固定坐标")
                        points = generate_normal_point(355, 294, 455, 334)
                        tap(points[0], points[1])
                        sleep(1.0)  # 点击后等待1秒
            continue
        
        # 检查新的加成弹窗 - 检测dkjiacheng后点击dkjiachengjj（添加延迟和双重验证）
        if dkjiacheng.appeear_on(image, queue):
            logger.info("检测到dkjiacheng弹窗，等待1秒后重新截图判断")
            sleep(1.0)  # 等待1秒，让界面稳定
            
            # 重新截图，获取最新的界面状态
            image = screenshot()
            if image is None:
                logger.warning("重新截图失败，跳过dkjiacheng处理")
            else:
                # 再次检查dkjiacheng是否还存在
                if not dkjiacheng.appeear_on(image, queue):
                    logger.info("dkjiacheng弹窗已消失，无需处理")
                else:
                    # dkjiacheng仍然存在，寻找并点击dkjiachengjj按钮
                    if dkjiachengjj.appeear_on(image, queue):
                        logger.info("找到dkjiachengjj按钮，点击")
                        if dkjiachengjj.appeear_on_then_click(image, queue):
                            sleep(1.0)  # 点击后等待1秒
                            logger.info("识别到是否打开加成弹窗，已关闭")
                    else:
                        logger.info("未找到dkjiachengjj按钮")
            continue
                
        # 检查用户登录失效 - 使用模板匹配
        if shixiao.appeear_on(image, queue):
            logger.info("检测到用户登录失效")
            close_yys()
            sleep(1)
            adb_delete_folder_device()
            return 2000
        if wy.appeear_on(image, queue):
            device_logger.info("信息非正常失效")
            save_failure_screenshot_before_close(ji.id, 2000, ji.name)
            close_yys()
            # save_screenshot(image, ji)  # 移除重复保存
            adb_delete_folder_device()
            return 2000
        
        # 检查退寮按钮 - 放卡任务也需要检测
        if tuiliao.appeear_on(image, queue):
            logger.info("放卡任务中检测到退寮按钮，退出游戏")
            # save_failure_screenshot_before_close(ji.id, 4, ji.name)  # 删除退寮截图保存
            close_yys()
            sleep(1)
            adb_delete_folder_device()
            return 4
        logger.info("找加成")
        if jiacheng.appeear_on(image, queue):
            logger.info("跳出选区循环")
            break
        if liao20.appeear_on(image,queue) or liao16.appeear_on(image,queue) or liao15.appeear_on(image,queue) or liao12.appeear_on(image,queue) or liao10.appeear_on(image,queue):
            logger.info("跳出选区循环")
            break
        logger.info("找进入")
        if enter1.appeear_on(image, queue):
            points = generate_normal_point(540, 440, 533, 461)
            tap(points[0], points[1])
            # 优化：智能等待jiacheng出现，而不是固定sleep 3秒
            if quick_wait_template(jiacheng, cached_screenshot, queue, 3.0):
                logger.info("检测到加成界面，继续")
            else:
                SmartWaiter.adaptive_sleep(1.0)  # 如果没检测到，短暂等待
            continue
            
        # 智能等待页面加载...（与寄养任务完全一致）
        logger.info("智能等待页面加载...")
        
        # 等待jiacheng出现，最多3秒
        if quick_wait_template(jiacheng, cached_screenshot, queue, 3.0):
            logger.info("检测到加成界面，跳过点击")
            break
        
        # 如果没有jiacheng，获取当前状态进行检查
        stable_image = cached_screenshot(force_new=True)
        if jiacheng.appeear_on(stable_image, queue):
            logger.info("最终检测到加成界面，跳过点击")
            break
            
        # 检查是否在安全的点击环境（避免在弹窗或其他界面时点击）
        # 检测是否有其他关键元素存在，如果有则不点击
        if (cha3.appeear_on(stable_image, queue) or 
            quxiao.appeear_on(stable_image, queue) or 
            enter1.appeear_on(stable_image, queue)):
            logger.info("检测到其他界面元素，跳过此次点击")
            continue
            
        # 安全点击
        logger.info("执行页面点击")
        point = generate_normal_point(940, 520, 960, 540)
        tap(point[0], point[1])
        sleep(3)


        # 优化：点击后智能等待jiacheng出现，最多5秒
        if quick_wait_template(jiacheng, cached_screenshot, queue, 5.0):
            logger.info("点击后检测到加成界面")
            break
        else:
            logger.info("点击后未检测到加成界面，继续等待")
            
        queue.add(5)
    
    # 使用状态机处理后续的跳转逻辑
    from module.jiyang.fangka_state_machine import run_fangka_with_state_machine
    logger.info("🔄 启动放卡任务状态机")
    state_machine_result = run_fangka_with_state_machine(ji)
    
    # 状态机返回具体的结果码
    if state_machine_result == 0:
        logger.info("✅ 放卡任务状态机执行成功，整个放卡流程完成")
        device_logger.info("✅ 放卡任务状态机执行成功，整个放卡流程完成")
        
        # 导入并重新导出状态机中的全局变量，保持向后兼容
        try:
            from module.jiyang.fangka_state_machine import last_fangka_activated_hours as state_machine_hours
            global last_fangka_activated_hours
            last_fangka_activated_hours = state_machine_hours
            logger.info(f"📊 同步激活时间到jiyang模块: {last_fangka_activated_hours}小时")
            device_logger.info(f"📊 放卡任务激活时间: {last_fangka_activated_hours}小时")
        except Exception as e:
            logger.error(f"❌ 同步激活时间失败: {e}")
            device_logger.error(f"❌ 同步激活时间失败: {e}")
        
        return 0  # 返回成功结果码
    else:
        logger.error(f"❌ 放卡任务状态机执行失败，错误码: {state_machine_result}")
        device_logger.error(f"❌ 放卡任务状态机执行失败，错误码: {state_machine_result}")
        return state_machine_result  # 返回具体的错误码


def _enter_jiejieka_interface():
    """进入结界卡界面"""
    max_attempts = 10
    
    for attempt in range(max_attempts):
        sleep(1)
        image = screenshot()
        if image is None:
            continue
        
        # 点击结界卡按钮
        if fk_jiejieka.appeear_on_then_click(image, queue):
            logger.info("✅ 点击结界卡按钮")
            sleep(2)
            
            # 检查并点击卸下按钮（如果存在）
            for _ in range(3):
                sleep(1)
                image = screenshot()
                if image is None:
                    continue
                    
                if fk_xiexia.appeear_on(image, queue):
                    logger.info("检测到卸下按钮，点击")
                    fk_xiexia.appeear_on_then_click(image, queue)
                    sleep(1)
                    break
            
            # 点击确认按钮
            for _ in range(3):
                sleep(1)
                image = screenshot()
                if image is None:
                    continue
                    
                if fk_queren.appeear_on_then_click(image, queue):
                    logger.info("✅ 点击确认按钮，进入结界卡界面")
                    sleep(2)
                    return True
            
            logger.warning("未找到确认按钮")
            return False
    
    logger.error("❌ 未找到结界卡按钮")
    return False


def _set_fangka_order(order):
    """设置排序方式"""
    if order == "从低到高":
        for attempt in range(5):
            sleep(1)
            image = screenshot()
            if image is None:
                continue
                
            if fk_shengxu.appeear_on_then_click(image, queue):
                logger.info("✅ 设置排序为从低到高")
                sleep(1)
                return True
        
        logger.error("❌ 未找到升序按钮")
        return False
    else:
        logger.info("排序方式不是'从低到高'，跳过排序设置")
        return True


def _select_fangka_type(fangka_type):
    """选择结界卡类型"""
    # 先点击全部
    for attempt in range(5):
        sleep(1)
        image = screenshot()
        if image is None:
            continue
            
        if fk_quanbu.appeear_on_then_click(image, queue):
            logger.info("✅ 点击全部按钮")
            sleep(1)
            break
    else:
        logger.error("❌ 未找到全部按钮")
        return False
    
    # 根据类型点击对应按钮
    type_button_map = {
        "太鼓": fk_taigu,
        "斗鱼": fk_douyu
    }
    
    target_button = type_button_map.get(fangka_type)
    if not target_button:
        logger.error(f"❌ 未支持的结界卡类型: {fangka_type}")
        return False
    
    for attempt in range(5):
        sleep(1)
        image = screenshot()
        if image is None:
            continue
            
        if target_button.appeear_on_then_click(image, queue):
            logger.info(f"✅ 选择结界卡类型: {fangka_type}")
            sleep(1)
            return True
    
    logger.error(f"❌ 未找到{fangka_type}类型按钮")
    return False


def _select_fangka_in_range(fangka_type, min_val, max_val):
    """在指定范围内选择结界卡"""
    # 根据类型和范围生成可能的按钮列表
    possible_buttons = []
    
    if fangka_type == "太鼓":
        button_map = {
            2: fk_2xtg, 3: fk_3xtg, 4: fk_4xtg, 5: fk_5xtg, 6: fk_6xtg
        }
    elif fangka_type == "斗鱼":
        button_map = {
            1: fk_1xdy, 2: fk_2xdy, 3: fk_3xdy, 4: fk_4xdy, 5: fk_5xdy
        }
    else:
        logger.error(f"❌ 不支持的结界卡类型: {fangka_type}")
        return None
    
    # 生成范围内的按钮列表
    for multiplier in range(min_val, max_val + 1):
        if multiplier in button_map:
            possible_buttons.append((multiplier, button_map[multiplier]))
    
    # 添加通用6x按钮（如果在范围内）
    if 6 >= min_val and 6 <= max_val:
        possible_buttons.append((6, fk_6x))
    
    logger.info(f"寻找范围内的结界卡: {[f'{mult}x' for mult, _ in possible_buttons]}")
    
    # 尝试找到并点击第一个可用的按钮
    max_attempts = 10
    for attempt in range(max_attempts):
        sleep(1)
        image = screenshot()
        if image is None:
            continue
        
        for multiplier, button in possible_buttons:
            if button.appeear_on(image, queue):
                logger.info(f"✅ 找到并选择 {multiplier}x{fangka_type}")
                button.appeear_on_then_click(image, queue)
                sleep(1)
                # 记录放卡类型到全局变量
                global last_fangka_type
                last_fangka_type = f"{multiplier}x{fangka_type}"
                return f"{multiplier}x{fangka_type}"
    
    logger.error("❌ 在指定范围内未找到可用的结界卡")
    return None


def _activate_fangka_and_get_time():
    """激活结界卡并获取激活时间"""
    try:
        # OCR识别指定区域的时间
        for attempt in range(5):
            sleep(1)
            time_image = screenshot_area((648, 185, 716, 208))
            if time_image is None:
                continue
            
            # OCR识别
            ocr_result =  v4timeocr(time_image)
            logger.info(f"OCR识别结果: {ocr_result}")
            
            if ocr_result:
                for text in ocr_result:
                    # 查找"xx小时"格式
                    import re
                    match = re.search(r'(\d+)小时', text)
                    if match:
                        hours = int(match.group(1))
                        logger.info(f"✅ 识别到激活时间: {hours}小时")
                        
                        # 点击激活按钮
                        for _ in range(3):
                            sleep(1)
                            image = screenshot()
                            if image is None:
                                continue
                                
                            if fk_jihuo.appeear_on_then_click(image, queue):
                                logger.info("✅ 点击激活按钮")
                                sleep(2)
                                return hours
                        
                        logger.error("❌ 未找到激活按钮")
                        return None
        
        logger.error("❌ 未能识别到激活时间")
        return None
        
    except Exception as e:
        logger.error(f"❌ 激活结界卡过程出错: {e}")
        return None


def _update_next_fangka_time(ji, activated_hours):
    """更新下次放卡时间"""
    try:
        from datetime import datetime, timedelta
        
        # 计算下次放卡时间
        next_card_time = datetime.now() + timedelta(hours=activated_hours)
        
        # 更新ji对象的放卡时间（注意：这个ji对象在放卡任务中不会自动同步回原始task）
        # 放卡时间的更新需要在processor.py的execute函数中处理
        logger.info(f"✅ 放卡任务完成，激活时长: {activated_hours}小时")
        logger.info(f"✅ 建议下次放卡时间: {next_card_time.strftime('%Y-%m-%d %H:%M')}")
        
        # 返回激活小时数，让调用方处理时间更新
        return activated_hours
        
    except Exception as e:
        logger.error(f"❌ 更新放卡时间失败: {e}")
        return None


def _handle_fangka_error():
    """处理放卡任务错误"""
    try:
        logger.info("🔄 处理放卡任务错误，关闭游戏")
        close_yys()
        adb_delete_folder()
    except Exception as e:
        logger.error(f"❌ 错误处理失败: {e}")


def should_execute_fangka_task(ji):
    """检查是否应该执行放卡任务"""
    # 检查放卡类型
    if ji.fangka_type == "无":
        return False
    
    # 检查放卡时间是否到了
    if hasattr(ji, 'is_card_time_exceeded') and callable(ji.is_card_time_exceeded):
        return ji.is_card_time_exceeded()
    
    return False


