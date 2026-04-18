import threading
import queue
import time
from dataclasses import dataclass
from typing import List, Dict, Optional, Tuple
import cv2
import numpy as np
from module.base.logger_manager import logger
from module.base.method.adb import screenshot, swipe_down, swipe_up
from module.jiyang.asserts import tg6x, tg4x5x, dy6x, dy5x, tg3x, dy4x, tg4x

@dataclass
class ScreenshotData:
    """截图数据类"""
    image: np.ndarray
    swipe_count: int
    timestamp: float
    is_quarter_back: bool = False  # 是否为上拉1/4回扫的截图

@dataclass
class RecognitionResult:
    """识别结果类"""
    found_type: str  # "6x太鼓", "5x太鼓", "6x斗鱼"
    swipe_count: int
    position: Optional[Tuple[int, int, int, int]] = None

class OptimizedJiyangScanner:
    """优化的寄养扫描器，使用多线程提高效率"""
    
    def __init__(self, max_swipes: int = 5, queue_size: int = 10):
        self.max_swipes = max_swipes
        self.screenshot_queue = queue.Queue(maxsize=queue_size)
        self.result_queue = queue.Queue()
        self.stop_event = threading.Event()
        self.found_targets = []
        self.lock = threading.Lock()
        
        # 预加载模板图像到内存，避免重复读取
        self._preload_templates()
        
    def _preload_templates(self):
        """预加载所有模板图像"""
        logger.info("预加载模板图像...")
        # 这些对象已经在 asserts.py 中定义
        self.templates = {
            "6x太鼓": tg6x,
            "5x太鼓": tg4x5x,
            "4x太鼓": tg4x,
            "6x斗鱼": dy6x,
            "5x斗鱼": dy5x,
            "4x斗鱼": dy4x,
            "3x太鼓": tg3x
        }
        
    def screenshot_worker(self):
        """截图线程工作函数"""
        swipe_count = 0
        logger.info("截图线程启动")
        
        while swipe_count < self.max_swipes and not self.stop_event.is_set():
            try:
                # 截图
                start_time = time.time()
                image = screenshot()
                
                if image is not None:
                    # 将截图放入队列
                    screenshot_data = ScreenshotData(
                        image=image,
                        swipe_count=swipe_count,
                        timestamp=start_time
                    )
                    
                    # 使用超时避免阻塞
                    self.screenshot_queue.put(screenshot_data, timeout=1.0)
                
                # 下拉
                swipe_down()
                swipe_count += 1
                
                # 减少等待时间
                time.sleep(0.8)  # 原来是1.5秒
                
                # 上拉1/4距离后再截图扫描
                from module.base.method.adb import swipe_up_quarter
                swipe_up_quarter()
                time.sleep(0.5)  # 短暂等待画面稳定
                
                # 再次截图
                quarter_image = screenshot()
                if quarter_image is not None:
                    # 将上拉回扫的截图也放入队列（标记为同一swipe_count但特殊处理）
                    quarter_data = ScreenshotData(
                        image=quarter_image,
                        swipe_count=swipe_count - 1,  # 使用相同的swipe_count表示是同一页
                        timestamp=time.time(),
                        is_quarter_back=True  # 标记为上拉回扫
                    )
                    self.screenshot_queue.put(quarter_data, timeout=1.0)
                
            except queue.Full:
                logger.warning("截图队列已满，等待处理...")
                time.sleep(0.2)
            except Exception as e:
                logger.error(f"截图线程错误: {e}")
                
        # 发送结束信号
        self.screenshot_queue.put(None)
        logger.info("截图线程结束")
        
    def recognition_worker(self):
        """识别线程工作函数"""
        logger.info("识别线程启动")
        
        while not self.stop_event.is_set():
            try:
                # 从队列获取截图，使用短超时避免死锁
                screenshot_data = self.screenshot_queue.get(timeout=0.5)
                
                if screenshot_data is None:  # 结束信号
                    break
                    
                # 并行识别所有模板
                self._parallel_recognition(screenshot_data)
                
            except queue.Empty:
                # 队列为空，继续循环
                continue
            except Exception as e:
                logger.error(f"识别线程错误: {e}")
                
        logger.info("识别线程结束")
        
    def _parallel_recognition(self, screenshot_data: ScreenshotData):
        """并行识别多个模板"""
        image = screenshot_data.image
        swipe_count = screenshot_data.swipe_count
        
        # 转换为灰度图一次，供所有模板使用
        gray_image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        
        # 存储当前图片中的所有检测结果
        current_detections = []
        
        # 检查每个模板
        for template_name, template_obj in self.templates.items():
            match_result = self._quick_template_match_with_position(gray_image, template_obj, template_name)
            if match_result is not None:
                score, position = match_result
                current_detections.append({
                    "type": template_name,
                    "swipe_count": swipe_count,
                    "template_obj": template_obj,
                    "score": score,
                    "position": position
                })
        
        # 对4x太鼓和5x太鼓进行去重
        filtered_detections = self._filter_duplicate_4x5x(current_detections)
        
        # 将过滤后的结果加入队列
        for detection in filtered_detections:
            logger.info(f"找到 {detection['type']} (下拉{detection['swipe_count']}次, 分数{detection['score']:.3f})")
            
            with self.lock:
                self.found_targets.append({
                    "type": detection["type"],
                    "swipe_count": detection["swipe_count"],
                    "template_obj": detection["template_obj"]
                })
                
            # 将结果放入结果队列
            result = RecognitionResult(
                found_type=detection["type"],
                swipe_count=detection["swipe_count"]
            )
            self.result_queue.put(result)
    
    def _filter_duplicate_4x5x(self, detections):
        """过滤所有重复检测（全局去重）"""
        if not detections:
            return detections
        
        # 按位置分组，每个位置保留分数最高的检测
        position_groups = {}
        
        for det in detections:
            pos = det["position"]
            # 使用位置的粗略坐标作为key（30像素容差）
            pos_key = (pos[0] // 30, pos[1] // 30)
            
            if pos_key not in position_groups:
                position_groups[pos_key] = []
            position_groups[pos_key].append(det)
        
        # 每个位置组只保留分数最高的检测
        filtered_detections = []
        for pos_key, group in position_groups.items():
            if len(group) == 1:
                filtered_detections.append(group[0])
            else:
                # 按分数降序排序，取最高分
                group.sort(key=lambda x: x["score"], reverse=True)
                best_det = group[0]
                filtered_detections.append(best_det)
                
                # 记录去重信息
                for det in group[1:]:
                    logger.debug(f"去重: {det['type']}(分数:{det['score']:.3f}) 被 {best_det['type']}(分数:{best_det['score']:.3f}) 替代，位置({det['position'][0]}, {det['position'][1]})")
        
        return filtered_detections
                
    def _quick_template_match_with_position(self, gray_image: np.ndarray, template_obj, template_name: str = ""):
        """快速模板匹配，返回分数和位置"""
        try:
            if template_obj.image is None:
                return None
                
            template_gray = cv2.cvtColor(template_obj.image, cv2.COLOR_BGR2GRAY)
            
            # 使用更快的匹配方法
            result = cv2.matchTemplate(gray_image, template_gray, cv2.TM_CCOEFF_NORMED)
            
            # 对4x太鼓和5x太鼓使用阈值0.85，其他模板使用0.6
            if template_name in ["4x太鼓", "5x太鼓"]:
                threshold = 0.85
            else:
                threshold = 0.6
            
            min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
            
            if max_val >= threshold:
                return (max_val, max_loc)  # 返回分数和位置
            else:
                return None
            
        except Exception as e:
            logger.error(f"模板匹配错误: {e}")
            return None
    
    def _quick_template_match(self, gray_image: np.ndarray, template_obj, template_name: str = "") -> bool:
        """快速模板匹配，只返回是否找到"""
        result = self._quick_template_match_with_position(gray_image, template_obj, template_name)
        return result is not None
            
    def scan(self, mode: str, kuaqu: bool = False) -> Dict:
        """
        执行扫描
        
        参数:
            mode: 寄养模式
            kuaqu: 是否跨区
            
        返回:
            扫描结果字典
        """
        # 启动线程
        screenshot_thread = threading.Thread(target=self.screenshot_worker, daemon=True)
        recognition_thread = threading.Thread(target=self.recognition_worker, daemon=True)
        
        screenshot_thread.start()
        recognition_thread.start()
        
        # 等待线程完成
        screenshot_thread.join()
        recognition_thread.join()
        
        # 根据模式选择最优目标
        return self._select_best_target(mode)
        
    def _select_best_target(self, mode: str) -> Dict:
        """根据模式选择最优目标"""
        if not self.found_targets:
            return {"found": False}
            
        # 设置优先级
        priority_map = self._get_priority_map(mode)
        
        # 按优先级排序
        sorted_targets = sorted(
            self.found_targets,
            key=lambda x: (priority_map.get(x["type"], 999), x["swipe_count"])
        )
        
        best_target = sorted_targets[0]
        return {
            "found": True,
            "target": best_target,
            "all_targets": self.found_targets
        }
        
    def _get_priority_map(self, mode: str) -> Dict[str, int]:
        """获取优先级映射"""
        if mode in ["勾玉", "勾玉优先"]:
            return {
                "6x太鼓": 1,
                "5x太鼓": 2,
                "4x太鼓": 3,
                "6x斗鱼": 4,
                "5x斗鱼": 5,
                "4x斗鱼": 6,
                "3x太鼓": 7
            }
        elif mode in ["体力", "体力优先"]:
            return {
                "6x斗鱼": 1,
                "5x斗鱼": 2,
                "4x斗鱼": 3,
                "6x太鼓": 4,
                "5x太鼓": 5,
                "4x太鼓": 6,
                "3x太鼓": 7
            }
        elif mode == "6x太鼓":
            # 6x太鼓模式：只关注6x太鼓，其他都是极低优先级
            return {
                "6x太鼓": 1,
                "5x太鼓": 999,
                "4x太鼓": 999,
                "6x斗鱼": 999,
                "5x斗鱼": 999,
                "4x斗鱼": 999,
                "3x太鼓": 999
            }
        else:
            # 默认优先级
            return {
                "6x太鼓": 1,
                "5x太鼓": 2,
                "4x太鼓": 3,
                "6x斗鱼": 4,
                "5x斗鱼": 5,
                "4x斗鱼": 6,
                "3x太鼓": 7
            }


def optimized_jiyang_logic(oo):
    """
    优化的寄养逻辑：扫描时遇到顶级目标立即寄养，否则完整扫描后选择最优
    """
    from module.jiyang.jiyang import start
    import time
    
    # 获取自定义配置（如果有）
    custom_config = getattr(oo, 'custom_priority', None)
    
    # 如果是自定义优先级但没有配置，记录日志
    if oo.mode == "自定义优先级" and not custom_config:
        logger.warning("自定义优先级模式但未收到配置，降级为勾玉优先模式")
    elif oo.mode == "自定义优先级" and custom_config:
        logger.info(f"使用自定义优先级配置，顶级目标: {custom_config.get('top_targets', [])}")
    
    # 定义顶级目标
    top_targets = get_top_priority_targets(oo.mode, custom_config)
    all_targets = []  # 存储找到的非顶级目标
    
    logger.info(f"寄养模式: {oo.mode}, 顶级目标: {top_targets}")
    
    if oo.kuaqu == "是":
        logger.info("kuaqu=是：先扫描跨区，再扫描同区")
        
        # 1. 准备跨区扫描（包含首页检测）
        prepare_result = prepare_cross_server_for_scanning(oo, top_targets)
        if prepare_result.get("jihao_detected"):
            logger.info("跨区首页检测到挤号，返回2")
            return 2  # 返回挤号信号
        if prepare_result.get("retry_needed"):
            logger.info("跨区首页顶级目标寄养失败，需要回退重试")
            return 100  # Return special value for retry
        if prepare_result.get("immediate_foster"):
            logger.info(f"跨区首页顶级目标 {prepare_result['target']} 已成功寄养")
            return 0
        
        # 2. 扫描跨区
        result = scan_area_with_recording(oo, "跨区", top_targets, custom_config)
        
        # 检查是否被挤号
        if result.get("jihao_detected"):
            logger.info("跨区扫描时检测到挤号，返回2")
            return 2  # 返回挤号信号
        
        # 检查是否需要回退
        if result.get("retry_needed"):
            logger.info("跨区扫描时寄养失败，需要回退重试")
            return 100
        
        # 安全地获取所有目标
        if isinstance(result, dict) and "all_targets" in result:
            all_targets.extend(result["all_targets"])
        elif isinstance(result, dict):
            # 如果result是字典但没有all_targets键，说明可能有异常
            logger.warning(f"扫描结果缺少all_targets键: {result}")
            all_targets.extend(result.get("all_targets", []))
        
        if result.get("found_top_target"):
            # 检查是否已经即时寄养成功
            if result.get("immediate_success"):
                logger.info(f"跨区顶级目标 {result['top_target']} 已成功寄养")
                return 0
            # 否则走原流程
            logger.info(f"跨区发现顶级目标 {result['top_target']}，执行原流程寄养")
            exec_result = execute_jiyang_from_top_in_area(oo, result["top_target"], "跨区")
            if exec_result == 2:
                logger.info("执行寄养时检测到挤号，返回2")
                return 2
            return exec_result
        
        # 3. 扫描同区
        switch_to_same_server()
        result = scan_area_with_recording(oo, "同区", top_targets, custom_config)
        
        # 检查是否被挤号
        if result.get("jihao_detected"):
            logger.info("同区扫描时检测到挤号，返回2")
            return 2  # 返回挤号信号
        
        # 检查是否需要回退
        if result.get("retry_needed"):
            logger.info("同区扫描时寄养失败，需要回退重试")
            return 100
        
        # 安全地获取所有目标
        if isinstance(result, dict) and "all_targets" in result:
            all_targets.extend(result["all_targets"])
        elif isinstance(result, dict):
            # 如果result是字典但没有all_targets键，说明可能有异常
            logger.warning(f"扫描结果缺少all_targets键: {result}")
            all_targets.extend(result.get("all_targets", []))
        
        if result.get("found_top_target"):
            # 检查是否已经即时寄养成功
            if result.get("immediate_success"):
                logger.info(f"同区顶级目标 {result['top_target']} 已成功寄养")
                return 0
            # 否则走原流程
            logger.info(f"同区发现顶级目标 {result['top_target']}，执行原流程寄养")
            exec_result = execute_jiyang_from_top_in_area(oo, result["top_target"], "同区")
            if exec_result == 2:
                logger.info("执行寄养时检测到挤号，返回2")
                return 2
            return exec_result
            
    else:
        logger.info("kuaqu=否：先扫描同区，再扫描跨区")
        
        # 1. 扫描同区
        result = scan_area_with_recording(oo, "同区", top_targets, custom_config)
        
        # 检查是否被挤号
        if result.get("jihao_detected"):
            logger.info("同区扫描时检测到挤号，返回2")
            return 2  # 返回挤号信号
        
        # 检查是否需要回退
        if result.get("retry_needed"):
            logger.info("同区扫描时寄养失败，需要回退重试")
            return 100
        
        # 安全地获取所有目标
        if isinstance(result, dict) and "all_targets" in result:
            all_targets.extend(result["all_targets"])
        elif isinstance(result, dict):
            # 如果result是字典但没有all_targets键，说明可能有异常
            logger.warning(f"扫描结果缺少all_targets键: {result}")
            all_targets.extend(result.get("all_targets", []))
        
        if result.get("found_top_target"):
            # 检查是否已经即时寄养成功
            if result.get("immediate_success"):
                logger.info(f"同区顶级目标 {result['top_target']} 已成功寄养")
                return 0
            # 否则走原流程
            logger.info(f"同区发现顶级目标 {result['top_target']}，执行原流程寄养")
            exec_result = execute_jiyang_from_top_in_area(oo, result["top_target"], "同区")
            if exec_result == 2:
                logger.info("执行寄养时检测到挤号，返回2")
                return 2
            return exec_result
        
        # 2. 准备跨区扫描（包含首页检测）
        prepare_result = prepare_cross_server_for_scanning(oo, top_targets)
        if prepare_result.get("jihao_detected"):
            logger.info("跨区首页检测到挤号，返回2")
            return 2  # 返回挤号信号
        if prepare_result.get("retry_needed"):
            logger.info("跨区首页顶级目标寄养失败，需要回退重试")
            return 100  # Return special value for retry
        if prepare_result.get("immediate_foster"):
            logger.info(f"跨区首页顶级目标 {prepare_result['target']} 已成功寄养")
            return 0
        
        # 3. 扫描跨区
        result = scan_area_with_recording(oo, "跨区", top_targets, custom_config)
        
        # 检查是否被挤号
        if result.get("jihao_detected"):
            logger.info("跨区扫描时检测到挤号，返回2")
            return 2  # 返回挤号信号
        
        # 检查是否需要回退
        if result.get("retry_needed"):
            logger.info("跨区扫描时寄养失败，需要回退重试")
            return 100
        
        # 安全地获取所有目标
        if isinstance(result, dict) and "all_targets" in result:
            all_targets.extend(result["all_targets"])
        elif isinstance(result, dict):
            # 如果result是字典但没有all_targets键，说明可能有异常
            logger.warning(f"扫描结果缺少all_targets键: {result}")
            all_targets.extend(result.get("all_targets", []))
        
        if result.get("found_top_target"):
            # 检查是否已经即时寄养成功
            if result.get("immediate_success"):
                logger.info(f"跨区顶级目标 {result['top_target']} 已成功寄养")
                return 0
            # 否则走原流程
            logger.info(f"跨区发现顶级目标 {result['top_target']}，执行原流程寄养")
            exec_result = execute_jiyang_from_top_in_area(oo, result["top_target"], "跨区")
            if exec_result == 2:
                logger.info("执行寄养时检测到挤号，返回2")
                return 2
            return exec_result
    
    # 3. 没找到顶级目标，从记录的目标中选择最优
    if not all_targets:
        logger.info("扫描结束：未找到任何寄养目标")
        # Check if already attempted retry
        if not hasattr(oo, '_retry_attempted'):
            oo._retry_attempted = False
        
        if not oo._retry_attempted:
            logger.info("未找到任何目标，准备回退到主界面重试")
            oo._retry_attempted = True
            return 100  # Return special value for retry
        else:
            logger.info("已经尝试过回退，返回失败")
            return 1
    
    best_target = select_best_target_from_all(oo.mode, all_targets, custom_config)
    if not best_target:
        logger.info("扫描结束：无合适的寄养目标")
        # Check if already attempted retry
        if not hasattr(oo, '_retry_attempted'):
            oo._retry_attempted = False
        
        if not oo._retry_attempted:
            logger.info("无合适的目标，准备回退到主界面重试")
            oo._retry_attempted = True
            return 100  # Return special value for retry
        else:
            logger.info("已经尝试过回退，返回失败")
            return 1
    
    logger.info(f"选择次优目标寄养: {best_target['type']} (位于{best_target['area']})")
    
    # 4. 从顶部寄养最优目标
    exec_result = execute_jiyang_from_top_in_area(oo, best_target["type"], best_target["area"])
    if exec_result == 2:
        logger.info("执行寄养时检测到挤号，返回2")
        return 2
    return exec_result


def get_top_priority_targets(mode, custom_config=None):
    """获取顶级目标列表（扫描时遇到立即寄养）"""
    if mode == "自定义优先级":
        if custom_config and 'top_targets' in custom_config:
            return custom_config.get('top_targets', [])
        else:
            # 无配置时降级为勾玉优先
            logger.info("自定义优先级无配置，使用勾玉优先的顶级目标")
            return ["6x太鼓"]
    elif mode in ["勾玉", "勾玉优先"]:
        return ["6x太鼓"]  # 勾玉优先时，6x太鼓是顶级目标
    elif mode in ["体力", "体力优先"]:
        return ["6x斗鱼"]  # 体力优先时，6x斗鱼是顶级目标
    elif mode == "6x太鼓":
        return ["6x太鼓"]
    else:  # 默认
        return ["6x太鼓", "6x斗鱼"]


def prepare_cross_server_for_scanning(oo=None, top_targets=None):
    """准备跨区扫描：切换到跨区，检查顶级目标，快速拉动刷新列表，再切换回来，最后切换到跨区开始扫描
    
    参数:
        oo: 任务对象（可选，用于立即寄养）
        top_targets: 顶级目标列表（可选，用于检测是否需要立即寄养）
    
    返回:
        dict: 如果找到顶级目标并成功寄养，返回 {"immediate_foster": True, "target": 目标类型}
              如果需要回退重试，返回 {"retry_needed": True}
              否则返回 {"immediate_foster": False}
    """
    from module.jiyang.jiyang import generate_normal_point
    from module.base.method.adb import tap, swipe_down, screenshot
    from module.jiyang.bottom_detector import is_list_at_bottom, reset_bottom_detector
    import time
    
    from module.jiyang.jiyang import get_cross_server_swipe_count
    swipe_count = get_cross_server_swipe_count()
    
    logger.info(f"刷新跨区列表：切换跨区 → 检查顶级目标 → 快速拉动{swipe_count}页 → 切换本区 → 切换跨区")
    
    # 1. 切换到跨区
    points = generate_normal_point(252, 68, 332, 117)
    tap(points[0], points[1])
    time.sleep(2)
    
    # 1.5 检查当前页面是否有顶级目标（如果提供了参数）
    if oo is not None and top_targets is not None:
        logger.info("检查跨区首页是否有顶级目标...")
        image = screenshot()
        if image is not None:
            for target_type in top_targets:
                template_obj = get_template_by_type(target_type)
                if template_obj and template_obj.find_template_tupian(image):
                    # 如果是6x太鼓，需要额外确认
                    if target_type == "6x太鼓":
                        logger.info(f"跨区首页发现6x太鼓，需要额外确认")
                        # 点击已经在find_template_tupian中完成
                        time.sleep(1)  # 等待弹窗出现
                        
                        # 截图检查是否有sure_6xtg
                        confirm_image = screenshot()
                        if confirm_image is not None:
                            from module.jiyang.asserts import sure_6xtg
                            if sure_6xtg.find_template_no_click(confirm_image):
                                logger.info(f"确认是真正的6x太鼓，执行寄养")
                                from module.jiyang.jiyang import start
                                result = start(oo)
                                if result == 0:
                                    logger.info(f"6x太鼓寄养成功")
                                    import module.jiyang.jiyang as jiyang_module
                                    jiyang_module.last_jiyang_target = target_type
                                    return {"immediate_foster": True, "target": target_type}
                                elif result == 1:
                                    logger.warning(f"6x太鼓寄养失败（坑位被占用），需要回退重试")
                                    if not hasattr(oo, '_retry_attempted'):
                                        oo._retry_attempted = False
                                    if not oo._retry_attempted:
                                        oo._retry_attempted = True
                                        return {"retry_needed": True}
                                    else:
                                        logger.warning(f"6x太鼓寄养失败，继续刷新流程")
                                elif result == 2:
                                    logger.warning(f"6x太鼓寄养时被挤号")
                                    return {"jihao_detected": True}  # 返回挤号标志
                                else:
                                    logger.warning(f"6x太鼓寄养失败，继续刷新流程")
                            else:
                                logger.warning(f"未找到sure_6xtg，这不是真正的6x太鼓，不执行寄养")
                                # 不需要任何操作，继续检查其他目标
                                continue
                    else:
                        # 非6x太鼓，直接执行寄养
                        logger.info(f"跨区首页发现顶级目标 {target_type}，立即寄养")
                        from module.jiyang.jiyang import start
                        result = start(oo)
                        if result == 0:
                            logger.info(f"顶级目标 {target_type} 寄养成功")
                            import module.jiyang.jiyang as jiyang_module
                            jiyang_module.last_jiyang_target = target_type
                            return {"immediate_foster": True, "target": target_type}
                        elif result == 1:
                            logger.warning(f"顶级目标 {target_type} 寄养失败（坑位被占用），需要回退重试")
                            if not hasattr(oo, '_retry_attempted'):
                                oo._retry_attempted = False
                            if not oo._retry_attempted:
                                oo._retry_attempted = True
                                return {"retry_needed": True}
                            else:
                                logger.warning(f"顶级目标 {target_type} 寄养失败，继续刷新流程")
                        elif result == 2:
                            logger.warning(f"顶级目标 {target_type} 寄养时被挤号")
                            return {"jihao_detected": True}  # 返回挤号标志
                        else:
                            logger.warning(f"顶级目标 {target_type} 寄养失败，继续刷新流程")
    
    # 2. 快速拉动刷新跨区列表
    from module.jiyang.jiyang import get_swipe_delay_fast
    delay_fast = get_swipe_delay_fast()
    reset_bottom_detector()  # 重置到底检测器
    
    # 判断是否需要在快速滑动时检测
    should_check_during_fast_swipe = delay_fast > 2.3
    if should_check_during_fast_swipe:
        logger.info(f"快速滑动延时{delay_fast}秒 > 2.3秒，将在滑动时检测顶级目标")
    
    for i in range(swipe_count):
        # 检测是否到底
        image = screenshot()
        if image is not None and is_list_at_bottom(image):
            logger.info(f"跨区列表已到底，停止刷新（第{i+1}页）")
            break
        
        # 如果延时超过2.3秒，在快速滑动时也检测顶级目标
        if should_check_during_fast_swipe and oo is not None and top_targets is not None and image is not None:
            for target_type in top_targets:
                template_obj = get_template_by_type(target_type)
                if template_obj and template_obj.find_template_no_click(image):
                    logger.info(f"快速滑动时发现顶级目标 {target_type}，立即寄养")
                    # 点击目标
                    if template_obj.find_template_tupian(image):
                        if target_type == "6x太鼓":
                            logger.info(f"6x太鼓需要额外确认")
                            time.sleep(1)
                            confirm_image = screenshot()
                            if confirm_image is not None:
                                from module.jiyang.asserts import sure_6xtg
                                if sure_6xtg.find_template_no_click(confirm_image):
                                    logger.info(f"确认是真正的6x太鼓，执行寄养")
                                    from module.jiyang.jiyang import start
                                    result = start(oo)
                                    if result == 0:
                                        logger.info(f"快速滑动时6x太鼓寄养成功")
                                        import module.jiyang.jiyang as jiyang_module
                                        jiyang_module.last_jiyang_target = target_type
                                        return {"immediate_foster": True, "target": target_type}
                                    elif result == 1:
                                        logger.warning(f"快速滑动时6x太鼓寄养失败（坑位被占用）")
                                        if not hasattr(oo, '_retry_attempted'):
                                            oo._retry_attempted = False
                                        if not oo._retry_attempted:
                                            oo._retry_attempted = True
                                            return {"retry_needed": True}
                                    elif result == 2:
                                        logger.warning(f"快速滑动时6x太鼓寄养时被挤号")
                                        return {"jihao_detected": True}  # 返回挤号标志
                                else:
                                    logger.warning(f"未找到sure_6xtg，不是真正的6x太鼓")
                        else:
                            # 非6x太鼓，直接执行寄养
                            from module.jiyang.jiyang import start
                            result = start(oo)
                            if result == 0:
                                logger.info(f"快速滑动时顶级目标 {target_type} 寄养成功")
                                import module.jiyang.jiyang as jiyang_module
                                jiyang_module.last_jiyang_target = target_type
                                return {"immediate_foster": True, "target": target_type}
                            elif result == 1:
                                logger.warning(f"快速滑动时顶级目标 {target_type} 寄养失败（坑位被占用）")
                                if not hasattr(oo, '_retry_attempted'):
                                    oo._retry_attempted = False
                                if not oo._retry_attempted:
                                    oo._retry_attempted = True
                                    return {"retry_needed": True}
                            elif result == 2:
                                logger.warning(f"快速滑动时顶级目标 {target_type} 寄养时被挤号")
                                return {"jihao_detected": True}  # 返回挤号标志
                    break  # 找到一个顶级目标后停止检测其他
        
        swipe_down()
        time.sleep(delay_fast)  # 使用配置的快速拉动间隔
    
    # 3. 切换回本区
    points = generate_normal_point(150, 68, 230, 117)
    tap(points[0], points[1])
    time.sleep(2)
    
    # 4. 再切换到跨区，准备开始扫描
    points = generate_normal_point(252, 68, 332, 117)
    tap(points[0], points[1])
    time.sleep(2)
    
    return {"immediate_foster": False}


def apply_global_deduplication(detections):
    """对检测结果进行全局去重，每个位置只保留分数最高的检测"""
    if not detections:
        return detections
    
    # 按位置分组，每个位置保留分数最高的检测
    position_groups = {}
    
    for det in detections:
        pos = det["position"]
        # 使用位置的粗略坐标作为key（30像素容差）
        pos_key = (pos[0] // 30, pos[1] // 30)
        
        if pos_key not in position_groups:
            position_groups[pos_key] = []
        position_groups[pos_key].append(det)
    
    # 每个位置组只保留分数最高的检测
    filtered_detections = []
    for pos_key, group in position_groups.items():
        if len(group) == 1:
            filtered_detections.append(group[0])
        else:
            # 按分数降序排序，取最高分
            group.sort(key=lambda x: x["score"], reverse=True)
            best_det = group[0]
            filtered_detections.append(best_det)
            
            # 记录去重信息
            for det in group[1:]:
                logger.debug(f"全局去重: {det['type']}(分数:{det['score']:.3f}) 被 {best_det['type']}(分数:{best_det['score']:.3f}) 替代")
    
    return filtered_detections


def switch_to_cross_server():
    """切换到跨区（寄养时使用，不需要刷新列表）"""
    from module.jiyang.jiyang import generate_normal_point
    from module.base.method.adb import tap
    import time
    
    points = generate_normal_point(252, 68, 332, 117)
    tap(points[0], points[1])
    time.sleep(2)


def switch_to_same_server():
    """切换到同区"""
    from module.jiyang.jiyang import generate_normal_point
    from module.base.method.adb import tap
    import time
    
    points = generate_normal_point(150, 68, 230, 117)  # 同区按钮位置
    tap(points[0], points[1])
    time.sleep(2)


def scan_area_with_recording(oo, area_name, top_targets, custom_config=None):
    """
    快速扫描区域，记录结界卡，遇到顶级目标停止扫描
    返回值：
    - dict: {"found_top_target": True/False, "top_target": 目标类型, "all_targets": 所有找到的目标, "area": 区域}
    """
    from module.base.method.adb import swipe_down, screenshot
    from module.jiyang.bottom_detector import is_list_at_bottom, reset_bottom_detector
    from module.base.logger_manager import logger
    import time
    
    found_targets = []
    max_swipes = 8
    reset_bottom_detector()  # 重置到底检测器
    
    try:
        for swipe_count in range(max_swipes):
            image = screenshot()
            if image is None:
                continue
            
            # 根据模式决定扫描的目标类型
            if oo.mode == "6x太鼓":
                # 6x太鼓模式只扫描6x太鼓
                scan_target_types = ["6x太鼓"]
            elif oo.mode in ["勾玉", "勾玉优先"]:
                # 勾玉优先只扫描太鼓类（提供勾玉）
                scan_target_types = ["6x太鼓", "5x太鼓", "4x太鼓", "3x太鼓"]
            elif oo.mode in ["体力", "体力优先"]:
                # 体力优先只扫描斗鱼类（提供体力）
                scan_target_types = ["6x斗鱼", "5x斗鱼", "4x斗鱼"]
            else:
                # 其他模式扫描所有目标类型
                scan_target_types = ["6x太鼓", "5x太鼓", "4x太鼓", "6x斗鱼", "5x斗鱼", "4x斗鱼", "3x太鼓"]
            
            # 记录当前页是否发现任何目标
            found_any_in_page = False
            
            # 先收集当前页所有检测结果（带位置信息）
            current_page_detections = []
            gray_image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            
            for target_type in scan_target_types:
                template_obj = get_template_by_type(target_type)
                if template_obj and template_obj.image is not None:
                    # 获取模板匹配结果和位置
                    template_gray = cv2.cvtColor(template_obj.image, cv2.COLOR_BGR2GRAY)
                    result = cv2.matchTemplate(gray_image, template_gray, cv2.TM_CCOEFF_NORMED)
                    
                    # 根据目标类型设置阈值
                    if target_type in ["4x太鼓", "5x太鼓"]:
                        threshold = 0.85
                    else:
                        threshold = 0.8 if '太鼓' in target_type else 0.6
                    
                    min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
                    
                    if max_val >= threshold:
                        current_page_detections.append({
                            "type": target_type,
                            "swipe_count": swipe_count,
                            "area": area_name,
                            "score": max_val,
                            "position": max_loc
                        })
            
            # 对所有检测结果进行全局去重
            filtered_detections = apply_global_deduplication(current_page_detections)
            
            # 处理过滤后的检测结果
            for det in filtered_detections:
                found_any_in_page = True  # 当前页找到了目标
                target_type = det["type"]
                # 记录目标（不包含位置信息，保持向后兼容）
                target_info = {
                    "type": target_type,
                    "swipe_count": det["swipe_count"],
                    "area": det["area"]
                }
                found_targets.append(target_info)
                
                # 检查是否是顶级目标
                if target_type in top_targets:
                    logger.info(f"{area_name}扫描：发现顶级目标 {target_type} (页面{swipe_count+1})，尝试立即寄养")
                    
                    # 使用当前检测到的位置直接点击，而不是重新扫描
                    template_obj = get_template_by_type(target_type)
                    if template_obj:
                        # 直接使用已知的位置点击
                        pos = det["position"]
                        from module.base.method.adb import tap
                        # 计算点击位置（模板中心）
                        click_x = pos[0] + template_obj.image.shape[1] // 2
                        click_y = pos[1] + template_obj.image.shape[0] // 2
                        logger.info(f"点击顶级目标 {target_type} 位置: ({click_x}, {click_y})")
                        tap(click_x, click_y)
                        time.sleep(1)  # 等待响应
                        
                        # 现在检查是否成功点击
                        fresh_image = screenshot()
                        if fresh_image is not None:
                            # 如果是6x太鼓，需要额外确认
                            if target_type == "6x太鼓":
                                logger.info(f"6x太鼓需要额外确认，检查sure_6xtg")
                                # 已经点击过了，直接检查
                                
                                # 截图检查是否有sure_6xtg
                                confirm_image = fresh_image
                                if confirm_image is not None:
                                    from module.jiyang.asserts import sure_6xtg
                                    if sure_6xtg.find_template_no_click(confirm_image):
                                        logger.info(f"确认是真正的6x太鼓，执行寄养")
                                        from module.jiyang.jiyang import start
                                        result = start(oo)
                                        if result == 0:
                                            logger.info(f"6x太鼓寄养成功")
                                            import module.jiyang.jiyang as jiyang_module
                                            jiyang_module.last_jiyang_target = target_type
                                            return {
                                                "found_top_target": True,
                                                "top_target": target_type,
                                                "immediate_success": True,
                                                "all_targets": found_targets,
                                                "area": area_name
                                            }
                                        elif result == 1:
                                            logger.warning(f"6x太鼓寄养失败（坑位被占用）")
                                            # 检查是否需要回退重试
                                            if not hasattr(oo, '_retry_attempted'):
                                                oo._retry_attempted = False
                                            if not oo._retry_attempted:
                                                logger.info("准备回退重试")
                                                oo._retry_attempted = True
                                                return {
                                                    "retry_needed": True,
                                                    "all_targets": found_targets
                                                }
                                            else:
                                                logger.warning(f"已尝试过回退，继续扫描")
                                        elif result == 2:
                                            logger.warning(f"6x太鼓寄养时被挤号")
                                            return {
                                                "jihao_detected": True,
                                                "all_targets": found_targets
                                            }
                                        else:
                                            logger.warning(f"6x太鼓寄养失败")
                                    else:
                                        logger.warning(f"未找到sure_6xtg，这不是真正的6x太鼓，继续扫描")
                                        # 不需要任何操作，继续扫描流程
                                        continue  # 继续处理下一个检测结果
                            else:
                                # 非6x太鼓，已经点击，直接执行寄养
                                logger.info(f"已点击 {target_type}，执行寄养")
                                from module.jiyang.jiyang import start
                                result = start(oo)
                                if result == 0:
                                    logger.info(f"顶级目标 {target_type} 寄养成功")
                                    import module.jiyang.jiyang as jiyang_module
                                    jiyang_module.last_jiyang_target = target_type
                                    return {
                                        "found_top_target": True,
                                        "top_target": target_type,
                                        "immediate_success": True,
                                        "all_targets": found_targets,
                                        "area": area_name
                                    }
                                elif result == 1:
                                    logger.warning(f"顶级目标 {target_type} 寄养失败（坑位被占用）")
                                    # 检查是否需要回退重试
                                    if not hasattr(oo, '_retry_attempted'):
                                        oo._retry_attempted = False
                                    if not oo._retry_attempted:
                                        logger.info("准备回退重试")
                                        oo._retry_attempted = True
                                        return {
                                            "retry_needed": True,
                                            "all_targets": found_targets
                                        }
                                    else:
                                        logger.warning(f"已尝试过回退，继续原流程")
                                elif result == 2:
                                    logger.warning(f"顶级目标 {target_type} 寄养时被挤号")
                                    return {
                                        "jihao_detected": True,
                                        "all_targets": found_targets
                                    }
                                else:
                                    logger.warning(f"顶级目标 {target_type} 寄养失败，继续原流程")
                    else:
                        logger.info(f"未找到 {target_type} 的模板对象，继续扫描")
            
            # 检测是否到底（移到扫描后检测，避免第一页就误判）
            if swipe_count > 0 and is_list_at_bottom(image):  # 至少扫描过一页后再检测
                logger.info(f"{area_name}扫描：列表已到底，停止下拉（第{swipe_count+1}页）")
                break
            
            # 如果当前页没有找到任何目标，直接停止扫描
            if not found_any_in_page:
                logger.info(f"{area_name}扫描：当前页无寄养目标，停止扫描（第{swipe_count+1}页）")
                break
            
            # 继续下拉（根据区域使用不同延迟）
            if swipe_count < max_swipes - 1:
                swipe_down()
                # 下拉后等待画面稳定
                if area_name == "跨区":
                    from module.jiyang.jiyang import get_swipe_delay_cross
                    time.sleep(get_swipe_delay_cross())
                else:
                    from module.jiyang.jiyang import get_swipe_delay_local  
                    time.sleep(get_swipe_delay_local())
                
                # 下拉完成后额外等待0.5秒确保画面完全稳定
                time.sleep(0.5)
                
                # 上拉1/4距离后再扫描一次
                from module.base.method.adb import swipe_up_quarter
                swipe_up_quarter()
                time.sleep(0.5)  # 短暂等待画面稳定
                
                # 再次截图扫描
                quarter_image = screenshot()
                if quarter_image is not None:
                    # 记录当前页是否发现任何目标
                    found_any_in_quarter = False
                    
                    # 上拉回扫时也使用相同的扫描目标类型
                    for target_type in scan_target_types:
                        template_obj = get_template_by_type(target_type)
                        if template_obj and template_obj.find_template_no_click(quarter_image):
                            found_any_in_quarter = True
                            # 记录目标（标记为上拉回扫发现）
                            target_info = {
                                "type": target_type,
                                "swipe_count": swipe_count,
                                "area": area_name,
                                "found_in_quarter_back": True  # 标记为上拉回扫发现
                            }
                            # 检查是否已经记录过（避免重复）
                            already_found = any(
                                t["type"] == target_type and 
                                t["swipe_count"] == swipe_count and 
                                t["area"] == area_name 
                                for t in found_targets
                            )
                            if not already_found:
                                found_targets.append(target_info)
                                logger.info(f"{area_name}上拉回扫：发现 {target_type}")
                            
                            # 检查是否是顶级目标
                            if target_type in top_targets:
                                logger.info(f"{area_name}上拉回扫：发现顶级目标 {target_type}，尝试立即寄养")
                                
                                # 二次确认：重新截图并尝试点击
                                time.sleep(0.5)
                                fresh_image = screenshot()
                                if fresh_image is not None:
                                    template_obj = get_template_by_type(target_type)
                                    if template_obj and template_obj.find_template_tupian(fresh_image):
                                        # 如果是6x太鼓，需要额外确认
                                        if target_type == "6x太鼓":
                                            logger.info(f"6x太鼓需要额外确认，点击后检查sure_6xtg")
                                            template_obj.find_template_tupian(fresh_image)
                                            time.sleep(1)
                                            
                                            confirm_image = screenshot()
                                            if confirm_image is not None:
                                                from module.jiyang.asserts import sure_6xtg
                                                if sure_6xtg.find_template_no_click(confirm_image):
                                                    logger.info(f"确认是真正的6x太鼓，执行寄养")
                                                    from module.jiyang.jiyang import start
                                                    result = start(oo)
                                                    if result == 0:
                                                        logger.info(f"6x太鼓寄养成功")
                                                        import module.jiyang.jiyang as jiyang_module
                                                        jiyang_module.last_jiyang_target = target_type
                                                        return {
                                                            "found_top_target": True,
                                                            "top_target": target_type,
                                                            "immediate_success": True,
                                                            "all_targets": found_targets,
                                                            "area": area_name
                                                        }
                                                    elif result == 1:
                                                        logger.warning(f"6x太鼓寄养失败（坑位被占用）")
                                                        # 检查是否需要回退重试
                                                        if not hasattr(oo, '_retry_attempted'):
                                                            oo._retry_attempted = False
                                                        if not oo._retry_attempted:
                                                            logger.info("准备回退重试")
                                                            oo._retry_attempted = True
                                                            return {
                                                                "retry_needed": True,
                                                                "all_targets": found_targets
                                                            }
                                                        else:
                                                            logger.warning(f"已尝试过回退，继续扫描")
                                                    elif result == 2:
                                                        logger.warning(f"6x太鼓寄养时被挤号")
                                                        return {
                                                            "jihao_detected": True,
                                                            "all_targets": found_targets
                                                        }
                                                    else:
                                                        logger.warning(f"6x太鼓寄养失败")
                                                else:
                                                    logger.warning(f"未找到sure_6xtg，这不是真正的6x太鼓，继续扫描")
                                        else:
                                            # 非6x太鼓，直接执行寄养
                                            logger.info(f"确认找到 {target_type}，立即执行寄养")
                                            from module.jiyang.jiyang import start
                                            result = start(oo)
                                            if result == 0:
                                                logger.info(f"顶级目标 {target_type} 寄养成功")
                                                import module.jiyang.jiyang as jiyang_module
                                                jiyang_module.last_jiyang_target = target_type
                                                return {
                                                    "found_top_target": True,
                                                    "top_target": target_type,
                                                    "immediate_success": True,
                                                    "all_targets": found_targets,
                                                    "area": area_name
                                                }
                                            elif result == 1:
                                                logger.warning(f"顶级目标 {target_type} 寄养失败（坑位被占用）")
                                                # 检查是否需要回退重试
                                                if not hasattr(oo, '_retry_attempted'):
                                                    oo._retry_attempted = False
                                                if not oo._retry_attempted:
                                                    logger.info("准备回退重试")
                                                    oo._retry_attempted = True
                                                    return {
                                                        "retry_needed": True,
                                                        "all_targets": found_targets
                                                    }
                                                else:
                                                    logger.warning(f"已尝试过回退，继续原流程")
                                            elif result == 2:
                                                logger.warning(f"顶级目标 {target_type} 寄养时被挤号")
                                                return {
                                                    "jihao_detected": True,
                                                    "all_targets": found_targets
                                                }
                                            else:
                                                logger.warning(f"顶级目标 {target_type} 寄养失败，继续原流程")
                                    else:
                                        logger.info(f"二次确认未找到 {target_type}，继续原流程")
                                
                                # 如果即时寄养失败且不是6x太鼓误判，返回原流程
                                if target_type != "6x太鼓":
                                    return {
                                        "found_top_target": True,
                                        "top_target": target_type,
                                        "all_targets": found_targets,
                                        "area": area_name
                                    }
    
        logger.info(f"{area_name}扫描完成：记录{len(found_targets)}个目标")
        return {
            "found_top_target": False,
            "top_target": None,
            "all_targets": found_targets,
            "area": area_name
        }
    except Exception as e:
        logger.error(f"{area_name}扫描异常: {e}")
        # 确保返回正确的结构，避免KeyError
        return {
            "found_top_target": False,
            "top_target": None,
            "all_targets": found_targets,  # 至少返回已找到的目标
            "area": area_name
        }


def select_best_target_from_all(mode, all_targets, custom_config=None):
    """从所有目标中选择最优目标"""
    if not all_targets:
        return None
    
    # 定义优先级映射
    priority_map = get_priority_map_for_mode(mode, custom_config)
    
    # 过滤掉优先级为999的目标（不应该寄养的目标）
    valid_targets = [t for t in all_targets if priority_map.get(t["type"], 999) < 999]
    
    if not valid_targets:
        logger.info(f"模式 {mode} 下没有找到符合条件的寄养目标")
        return None
    
    # 按优先级排序
    valid_targets.sort(key=lambda x: priority_map.get(x["type"], 999))
    
    return valid_targets[0]


def get_priority_map_for_mode(mode, custom_config=None):
    """获取模式对应的优先级映射"""
    if mode == "自定义优先级":
        if custom_config and 'priorities' in custom_config:
            # 使用云端配置
            return {item['type']: item['priority'] 
                    for item in custom_config['priorities']}
        else:
            # 无配置时降级为勾玉优先
            logger.info("自定义优先级无配置，使用勾玉优先的优先级映射")
            return {
                "6x太鼓": 1, "5x太鼓": 2, "4x太鼓": 3, "3x太鼓": 4,
                "6x斗鱼": 999, "5x斗鱼": 999, "4x斗鱼": 999  # 斗鱼类不寄养
            }
    elif mode in ["勾玉", "勾玉优先"]:
        # 勾玉优先：只寄养太鼓类
        return {
            "6x太鼓": 1, "5x太鼓": 2, "4x太鼓": 3, "3x太鼓": 4,
            "6x斗鱼": 999, "5x斗鱼": 999, "4x斗鱼": 999  # 斗鱼类不寄养
        }
    elif mode in ["体力", "体力优先"]:
        # 体力优先：只寄养斗鱼类
        return {
            "6x斗鱼": 1, "5x斗鱼": 2, "4x斗鱼": 3,
            "6x太鼓": 999, "5x太鼓": 999, "4x太鼓": 999, "3x太鼓": 999  # 太鼓类不寄养
        }
    elif mode == "6x太鼓":
        return {
            "6x太鼓": 1, 
            "5x太鼓": 999, "4x太鼓": 999, "3x太鼓": 999,
            "6x斗鱼": 999, "5x斗鱼": 999, "4x斗鱼": 999
        }
    else:  # 默认：按原有优先级
        return {
            "6x太鼓": 1, "5x太鼓": 2, "4x太鼓": 3,
            "6x斗鱼": 4, "5x斗鱼": 5, "4x斗鱼": 6, "3x太鼓": 7
        }


def execute_jiyang_from_top_in_area(oo, target_type, target_area):
    """通过区域切换回到顶部，从顶部寻找目标寄养"""
    from module.base.method.adb import swipe_down, screenshot
    from module.jiyang.jiyang import start
    from module.jiyang.bottom_detector import is_list_at_bottom, reset_bottom_detector
    import time
    
    logger.info(f"执行寄养：{target_type} (位于{target_area})")
    
    # 1. 通过区域切换回到顶部
    if target_area == "跨区":
        logger.info("区域切换回顶部：跨区 → 同区 → 跨区")
        switch_to_cross_server()
        switch_to_same_server() 
        switch_to_cross_server()
    else:
        logger.info("区域切换回顶部：同区 → 跨区 → 同区")
        switch_to_same_server()
        switch_to_cross_server()
        switch_to_same_server()
    
    # 2. 从顶部开始寻找目标寄养
    max_swipes = 10
    reset_bottom_detector()  # 重置到底检测器
    
    for swipe_count in range(max_swipes):
        image = screenshot()
        if image is None:
            continue
        
        # 检测是否到底
        if is_list_at_bottom(image):
            logger.info(f"执行寄养：列表已到底，未找到 {target_type}（第{swipe_count+1}页）")
            break
        
        # 尝试找目标
        found_target = False
        template_obj = get_template_by_type(target_type)
        if template_obj and template_obj.find_template_tupian(image):
            # 如果是6x太鼓，需要额外确认
            if target_type == "6x太鼓":
                logger.info(f"找到6x太鼓，需要额外确认")
                # 点击已经在find_template_tupian中完成
                time.sleep(1)  # 等待弹窗出现
                
                # 截图检查是否有sure_6xtg
                confirm_image = screenshot()
                if confirm_image is not None:
                    from module.jiyang.asserts import sure_6xtg
                    if sure_6xtg.find_template_no_click(confirm_image):
                        logger.info(f"确认是真正的6x太鼓，执行寄养")
                        result = start(oo)
                        if result == 0:
                            logger.info("6x太鼓寄养成功")
                            import module.jiyang.jiyang as jiyang_module
                            jiyang_module.last_jiyang_target = target_type
                            return 0
                        elif result == 2:
                            logger.warning(f"6x太鼓寄养时被挤号")
                            return 2  # 直接返回2
                        else:
                            logger.warning(f"6x太鼓寄养失败，继续寻找下一个")
                    else:
                        logger.warning(f"未找到sure_6xtg，这不是真正的6x太鼓，不执行寄养")
                        # 不需要任何操作，继续寻找
            else:
                # 非6x太鼓，直接执行寄养
                found_target = True
                logger.info(f"找到目标 {target_type}，开始寄养")
                result = start(oo)
                if result == 0:
                    logger.info("寄养成功")
                    import module.jiyang.jiyang as jiyang_module
                    jiyang_module.last_jiyang_target = target_type
                    return 0
                elif result == 2:
                    logger.warning(f"寄养时被挤号")
                    return 2  # 直接返回2
                else:
                    logger.warning(f"寄养失败，继续寻找下一个")
        
        # 检查是否有任何寄养目标（扩展检测）
        if not found_target:
            # 检测页面是否有任何寄养目标
            any_targets = ["6x太鼓", "5x太鼓", "4x太鼓", "6x斗鱼", "5x斗鱼", "4x斗鱼", "3x太鼓"]
            has_any_target = False
            for check_type in any_targets:
                check_obj = get_template_by_type(check_type)
                if check_obj and check_obj.find_template_no_click(image):
                    has_any_target = True
                    break
            
            if not has_any_target:
                logger.info(f"执行寄养：当前页无任何寄养目标，停止寻找（第{swipe_count+1}页）")
                break
                
        # 继续下拉
        if swipe_count < max_swipes - 1:
            swipe_down()
            from module.jiyang.jiyang import get_swipe_delay
            time.sleep(get_swipe_delay())
    
    logger.warning(f"寄养失败：未找到目标 {target_type}")
    # Check if already attempted retry
    if not hasattr(oo, '_retry_attempted'):
        oo._retry_attempted = False
    
    if not oo._retry_attempted:
        logger.info("未找到目标，准备回退到主界面重试")
        oo._retry_attempted = True
        return 100  # Return special value for retry
    else:
        logger.info("已经尝试过回退，返回失败")
        return 1


def get_template_by_type(target_type):
    """根据类型获取模板对象"""
    from module.jiyang.asserts import tg6x, tg4x5x, dy6x, dy5x, tg4x, dy4x, tg3x
    
    template_map = {
        "6x太鼓": tg6x,
        "5x太鼓": tg4x5x,
        "4x太鼓": tg4x,
        "6x斗鱼": dy6x,
        "5x斗鱼": dy5x,
        "4x斗鱼": dy4x,
        "3x太鼓": tg3x
    }
    return template_map.get(target_type)


# 其他优化建议的实现
class BatchScreenshotOptimizer:
    """批量截图优化器 - 减少截图次数"""
    
    @staticmethod
    def capture_long_screenshot(swipes: int = 3) -> np.ndarray:
        """
        捕获长截图（通过拼接多次截图）
        """
        screenshots = []
        
        for i in range(swipes):
            img = screenshot()
            if img is not None:
                screenshots.append(img)
            swipe_down()
            time.sleep(0.5)
            
        # 拼接截图（简化版，实际需要处理重叠）
        if screenshots:
            return np.vstack(screenshots)
        return None
        
    @staticmethod
    def find_all_targets_in_long_image(long_image: np.ndarray) -> List[Dict]:
        """在长图中查找所有目标"""
        # 实现略，类似于常规识别但处理更大的图像
        pass


class CachedTemplateManager:
    """模板缓存管理器 - 优化模板加载"""
    
    _instance = None
    _templates = {}
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._load_all_templates()
        return cls._instance
        
    def _load_all_templates(self):
        """预加载所有模板并缓存"""
        logger.info("加载并缓存所有模板...")
        self._templates = {
            "6x太鼓": self._prepare_template(tg6x),
            "5x太鼓": self._prepare_template(tg4x5x),
            "4x太鼓": self._prepare_template(tg4x),
            "6x斗鱼": self._prepare_template(dy6x),
            "5x斗鱼": self._prepare_template(dy5x),
            "4x斗鱼": self._prepare_template(dy4x),
            "3x太鼓": self._prepare_template(tg3x)
        }
        
    def _prepare_template(self, template_obj):
        """预处理模板以提高匹配速度"""
        if template_obj.image is None:
            return None
            
        # 预先计算灰度图
        gray = cv2.cvtColor(template_obj.image, cv2.COLOR_BGR2GRAY)
        
        # 可以添加其他预处理，如边缘检测等
        return {
            "original": template_obj,
            "gray": gray,
            "shape": gray.shape
        }
        
    def get_template(self, name: str):
        """获取缓存的模板"""
        return self._templates.get(name)