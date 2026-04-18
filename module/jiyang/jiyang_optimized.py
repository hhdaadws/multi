import threading
import queue
import time
from dataclasses import dataclass
from typing import List, Dict, Optional, Tuple
import cv2
import numpy as np
from module.base.logger_manager import logger
from module.base.method.adb import screenshot, swipe_down, swipe_up
from module.jiyang.asserts import tg6x, jy_5xtg, jy_4xtg, dy6x, dy5x, dy4x, jy_6xty
from module.jiyang.color_verification import classify_4x_or_5x_taiko


def _get_match_threshold(target_type: str) -> float:
    """根据目标类型获取灰度匹配阈值"""
    if target_type in ("4x太鼓", "5x太鼓", "4x斗鱼", "5x斗鱼"):
        return 0.85  # 4x/5x模板灰度分数较低，需要较低阈值
    else:
        return 0.90  # 6x模板匹配分数更高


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
            "5x太鼓": jy_5xtg,
            "4x太鼓": jy_4xtg,
            "6x斗鱼": dy6x,
            "5x斗鱼": dy5x,
            "4x斗鱼": dy4x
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
                # 对4x/5x太鼓用LAB颜色分类确定真实类型
                real_type = template_name
                if template_name in ("4x太鼓", "5x太鼓"):
                    real_type = classify_4x_or_5x_taiko(
                        image, position,
                        template_obj.image.shape[0], template_obj.image.shape[1]
                    )
                current_detections.append({
                    "type": real_type,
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
            
            threshold = _get_match_threshold(template_name)

            min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)

            if max_val >= threshold:
                logger.debug(f"模板匹配成功: {template_name} score={max_val:.4f} >= {threshold}")
                return (max_val, max_loc)  # 返回分数和位置
            else:
                logger.debug(f"模板匹配失败: {template_name} score={max_val:.4f} < {threshold}")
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
                "4x斗鱼": 6
            }
        elif mode in ["体力", "体力优先"]:
            return {
                "6x斗鱼": 1,
                "5x斗鱼": 2,
                "4x斗鱼": 3,
                "6x太鼓": 4,
                "5x太鼓": 5,
                "4x太鼓": 6
            }
        elif mode == "6x太鼓":
            # 6x太鼓模式：只关注6x太鼓，其他都是极低优先级
            return {
                "6x太鼓": 1,
                "5x太鼓": 999,
                "4x太鼓": 999,
                "6x斗鱼": 999,
                "5x斗鱼": 999,
                "4x斗鱼": 999
            }
        else:
            # 默认优先级
            return {
                "6x太鼓": 1,
                "5x太鼓": 2,
                "4x太鼓": 3,
                "6x斗鱼": 4,
                "5x斗鱼": 5,
                "4x斗鱼": 6
            }


def optimized_jiyang_logic(oo):
    """
    优化的寄养逻辑：扫描时遇到顶级目标立即寄养，否则完整扫描后选择最优
    """
    from module.jiyang.jiyang import start
    from module.base.method.adb import screenshot
    import time
    
    # 获取自定义配置（如果有）
    custom_config = getattr(oo, 'custom_priority', None)
    
    # 如果是自定义优先级但没有配置，记录日志
    if oo.mode == "自定义优先级" and not custom_config:
        logger.warning("自定义优先级模式但未收到配置，使用默认优先级: 6x太鼓(1) > 6x斗鱼(2) > 5x太鼓(3) > 5x斗鱼(4)")
    elif oo.mode == "自定义优先级" and custom_config:
        logger.info(f"使用自定义优先级配置，顶级目标: {custom_config.get('top_targets', [])}")
    
    # 定义顶级目标
    top_targets = get_top_priority_targets(oo.mode, custom_config)
    all_targets = []  # 存储找到的非顶级目标
    
    logger.info(f"寄养模式: {oo.mode}, 顶级目标: {top_targets}")
    
    # 无论跨区设置如何，先检查同区第一页
    logger.info("首先检查同区第一页是否有顶级目标...")
    first_page_img = screenshot()
    if first_page_img is not None:
        # 收集所有顶级目标的检测结果
        first_page_detections = []
        gray_image = cv2.cvtColor(first_page_img, cv2.COLOR_BGR2GRAY)
        
        for target_type in top_targets:
            template_obj = get_template_by_type(target_type)
            if template_obj and template_obj.image is not None:
                template_gray = cv2.cvtColor(template_obj.image, cv2.COLOR_BGR2GRAY)
                result = cv2.matchTemplate(gray_image, template_gray, cv2.TM_CCOEFF_NORMED)
                
                threshold = _get_match_threshold(target_type)

                min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)

                if max_val >= threshold:
                    # 对4x/5x太鼓用LAB颜色分类确定真实类型
                    real_type = target_type
                    if target_type in ("4x太鼓", "5x太鼓"):
                        real_type = classify_4x_or_5x_taiko(
                            first_page_img, max_loc,
                            template_obj.image.shape[0], template_obj.image.shape[1]
                        )
                    first_page_detections.append({
                        "type": real_type,
                        "score": max_val,
                        "position": max_loc
                    })
                    logger.debug(f"首页检测到 {real_type}，分数: {max_val:.3f}, 位置: {max_loc}")
        
        # 对检测结果进行去重
        if first_page_detections:
            filtered_detections = apply_global_deduplication(first_page_detections)
            
            # 处理去重后的顶级目标
            for det in filtered_detections:
                target_type = det["type"]
                logger.info(f"同区第一页发现顶级目标 {target_type} (分数:{det['score']:.3f})，立即寄养")
                
                # 点击目标
                template_obj = get_template_by_type(target_type)
                if template_obj:
                    pos = det["position"]
                    from module.base.method.adb import tap
                    click_x = pos[0] + template_obj.image.shape[1] // 2
                    click_y = pos[1] + template_obj.image.shape[0] // 2
                    tap(click_x, click_y)
                    
                    if target_type == "6x太鼓":
                        # 6x太鼓需要额外确认
                        time.sleep(1)
                        confirm_image = screenshot()
                        if confirm_image is not None:
                            from module.jiyang.asserts import sure_6xtg
                            if sure_6xtg.find_template_no_click(confirm_image):
                                logger.info(f"确认是真正的6x太鼓，执行寄养")
                                result = start(oo)
                                if result == 0:
                                    logger.info(f"同区第一页6x太鼓寄养成功")
                                    import module.jiyang.jiyang as jiyang_module
                                    jiyang_module.last_jiyang_target = target_type
                                    return 0
                                elif result == 1:
                                    logger.warning(f"同区第一页6x太鼓寄养失败（坑位被占用），继续扫描流程")
                                    if not hasattr(oo, '_retry_attempted'):
                                        oo._retry_attempted = False
                                    if not oo._retry_attempted:
                                        oo._retry_attempted = True
                                        return 100  # 回退重试
                            else:
                                logger.warning(f"未找到sure_6xtg，不是真正的6x太鼓，继续扫描流程")
                                continue  # 继续检查其他检测结果
                    else:
                        # 非6x太鼓，直接执行寄养
                        result = start(oo)
                        if result == 0:
                            logger.info(f"同区第一页顶级目标 {target_type} 寄养成功")
                            import module.jiyang.jiyang as jiyang_module
                            jiyang_module.last_jiyang_target = target_type
                            return 0
                        elif result == 1:
                            logger.warning(f"同区第一页顶级目标 {target_type} 寄养失败（坑位被占用），继续扫描流程")
                            if not hasattr(oo, '_retry_attempted'):
                                oo._retry_attempted = False
                            if not oo._retry_attempted:
                                oo._retry_attempted = True
                                return 100  # 回退重试
    
    if oo.kuaqu == "是":
        logger.info("kuaqu=是：先扫描跨区，再扫描同区")
        
        # 1. 准备跨区扫描（包含首页检测）
        prepare_result = prepare_cross_server_for_scanning(oo, top_targets)
        if prepare_result.get("retry_needed"):
            logger.info("跨区首页顶级目标寄养失败，需要回退重试")
            return 100  # Return special value for retry
        if prepare_result.get("immediate_foster"):
            logger.info(f"跨区首页顶级目标 {prepare_result['target']} 已成功寄养")
            return 0
        
        # 2. 扫描跨区
        result = scan_area_with_recording(oo, "跨区", top_targets, custom_config)
        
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
            return execute_jiyang_from_top_in_area(oo, result["top_target"], "跨区", all_targets)
        
        # 3. 扫描同区
        switch_to_same_server()
        result = scan_area_with_recording(oo, "同区", top_targets, custom_config)
        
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
            return execute_jiyang_from_top_in_area(oo, result["top_target"], "同区", all_targets)
            
    else:
        logger.info("kuaqu=否：先扫描同区，再扫描跨区")
        
        # 1. 扫描同区
        result = scan_area_with_recording(oo, "同区", top_targets, custom_config)
        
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
            return execute_jiyang_from_top_in_area(oo, result["top_target"], "同区", all_targets)
        
        # 2. 准备跨区扫描（包含首页检测）
        prepare_result = prepare_cross_server_for_scanning(oo, top_targets)
        if prepare_result.get("retry_needed"):
            logger.info("跨区首页顶级目标寄养失败，需要回退重试")
            return 100  # Return special value for retry
        if prepare_result.get("immediate_foster"):
            logger.info(f"跨区首页顶级目标 {prepare_result['target']} 已成功寄养")
            return 0
        
        # 3. 扫描跨区
        result = scan_area_with_recording(oo, "跨区", top_targets, custom_config)
        
        # 检查是否被挤号
        if result.get("jihao_blocked"):
            logger.warning("跨区扫描时被挤号，返回3600表示需要等待1小时")
            return 3600
        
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
            return execute_jiyang_from_top_in_area(oo, result["top_target"], "跨区", all_targets)
    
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
    return execute_jiyang_from_top_in_area(oo, best_target["type"], best_target["area"], all_targets)


def get_top_priority_targets(mode, custom_config=None):
    """获取顶级目标列表（扫描时遇到立即寄养）"""
    if mode == "自定义优先级":
        if custom_config and 'top_targets' in custom_config:
            targets = custom_config.get('top_targets', [])
            # 确保6x太鼓始终是顶级目标
            if "6x太鼓" not in targets:
                targets = ["6x太鼓"] + targets
            return targets
        else:
            # 无配置时使用默认顶级目标
            logger.info("自定义优先级无配置，使用默认顶级目标: 6x太鼓")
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
    from module.base.method.adb import swipe_down, screenshot
    from module.jiyang.bottom_detector import is_list_at_bottom, is_list_at_top, reset_bottom_detector
    import time
    
    from module.jiyang.jiyang import get_cross_server_swipe_count
    swipe_count = get_cross_server_swipe_count()
    
    logger.info(f"刷新跨区列表：切换跨区 → 检查顶级目标 → 快速拉动{swipe_count}页 → 切换本区 → 切换跨区")
    
    # 1. 切换到跨区
    switch_to_cross_server()
    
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
        if image is not None:
            # 优先检测sure_6xtg（6x太鼓确认图标）
            found_6x, foster_result = check_and_foster_sure_6xtg(image, oo)
            if found_6x:
                if foster_result == 0:
                    return {"immediate_foster": True, "target": "6x太鼓"}
                else:
                    return {"retry_needed": True}
            
            # 检测xsjujue弹窗
            from module.jiyang.asserts import xsjujue
            if xsjujue.find_template_tupian(image):
                logger.info("快速下拉时检测到xsjujue弹窗，点击拒绝")
                time.sleep(0.5)
                image = screenshot()  # 重新截图
                if image is None:
                    continue
            
            if is_list_at_bottom(image):
                logger.info(f"跨区列表已到底，停止刷新（第{i+1}页）")
                break

            # 每7次下拉检测一次是否在顶部（说明列表很短，无需继续下拉）
            if (i + 1) % 7 == 0 and is_list_at_top(image):
                print(f"[顶部检测] 跨区快速刷新：检测到在顶部，停止（第{i+1}页）")
                logger.info(f"跨区列表在顶部，停止刷新（第{i+1}页）")
                break
        
        # 如果延时超过2.3秒，在快速滑动时也检测顶级目标
        if should_check_during_fast_swipe and oo is not None and top_targets is not None and image is not None:
            for target_type in top_targets:
                template_obj = get_template_by_type(target_type)
                if template_obj and template_obj.find_template_no_click(image):
                    logger.info(f"快速滑动时发现顶级目标 {target_type}，等待1秒后重新确认")
                    # 等待1秒让画面稳定
                    time.sleep(1)
                    # 重新截图确认
                    confirm_image = screenshot()
                    if confirm_image is not None and template_obj.find_template_tupian(confirm_image):
                        logger.info(f"确认顶级目标 {target_type} 存在，点击")
                        if target_type == "6x太鼓":
                            logger.info(f"6x太鼓需要额外确认")
                            time.sleep(1)
                            check_image = screenshot()
                            if check_image is not None:
                                from module.jiyang.asserts import sure_6xtg
                                if sure_6xtg.find_template_no_click(check_image):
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
                    else:
                        logger.info(f"重新确认未找到 {target_type}，继续滑动")
                    break  # 找到一个顶级目标后停止检测其他
        
        swipe_down()
        time.sleep(delay_fast)  # 使用配置的快速拉动间隔
        # 每7次下拉检测一次是否在顶部（说明列表很短，无需继续下拉）
        if (i + 1) % 7 == 0 and is_list_at_top():
            print(f"[顶部检测] 快速滑动：检测到在顶部，停止（第{i+1}页）")
            logger.info(f"快速滑动检测到在顶部，停止（第{i+1}页）")
            break
    
    # 3. 切换回本区
    switch_to_same_server()

    # 4. 再切换到跨区，准备开始扫描
    switch_to_cross_server()
    
    # 5. 上拉确保回到真正的顶部
    from module.base.method.adb import swipe_up
    logger.info("上拉确保列表回到顶部")
    swipe_up()
    time.sleep(1)  # 等待列表稳定
    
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
    """切换到跨区：点击 jy_kuaqu.png；找不到说明已在跨区，跳过切换"""
    from module.jiyang.jiyang import switch_to_cross_server as _switch
    _switch()


def switch_to_same_server():
    """切换到同区：点击 jy_haoyou.png；找不到说明已在同区，跳过切换"""
    from module.jiyang.jiyang import switch_to_same_server as _switch
    _switch()


def scan_area_with_recording(oo, area_name, top_targets, custom_config=None):
    """
    快速扫描区域，记录结界卡，遇到顶级目标停止扫描
    返回值：
    - dict: {"found_top_target": True/False, "top_target": 目标类型, "all_targets": 所有找到的目标, "area": 区域}
    """
    from module.base.method.adb import swipe_down, screenshot
    from module.jiyang.bottom_detector import is_list_at_bottom, is_list_at_top, reset_bottom_detector
    from module.base.logger_manager import logger
    import time
    
    found_targets = []
    # 同区扫描使用50次最大下拉（硬编码不可配置），跨区保持40次
    if area_name == "同区":
        max_swipes = 50
    else:
        max_swipes = 40
    reset_bottom_detector()  # 重置到底检测器
    
    try:
        for swipe_count in range(max_swipes):
            image = screenshot()
            if image is None:
                continue
            
            # 优先检测sure_6xtg（6x太鼓确认图标）
            found_6x, foster_result = check_and_foster_sure_6xtg(image, oo)
            if found_6x:
                if foster_result == 0:
                    return {"found_top_target": True, "top_target": "6x太鼓", "all_targets": found_targets, "area": area_name}
                else:
                    return {"retry_needed": True}
            
            # 检测xsjujue弹窗
            from module.jiyang.asserts import xsjujue
            if xsjujue.find_template_tupian(image):
                logger.info(f"{area_name}扫描时检测到xsjujue弹窗，点击拒绝")
                time.sleep(0.5)
                image = screenshot()  # 重新截图
                if image is None:
                    continue
            
            # 根据模式决定扫描的目标类型
            if oo.mode == "6x太鼓":
                # 6x太鼓模式只扫描6x太鼓
                scan_target_types = ["6x太鼓"]
            elif oo.mode in ["勾玉", "勾玉优先"]:
                # 勾玉优先只扫描太鼓类（提供勾玉）
                scan_target_types = ["6x太鼓", "5x太鼓"]
            elif oo.mode in ["体力", "体力优先"]:
                # 体力优先只扫描斗鱼类（提供体力）
                scan_target_types = ["6x斗鱼", "5x斗鱼", "4x斗鱼"]
            else:
                # 其他模式扫描所有目标类型
                scan_target_types = ["6x太鼓", "5x太鼓", "4x太鼓", "6x斗鱼", "5x斗鱼", "4x斗鱼"]
            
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
                    
                    threshold = _get_match_threshold(target_type)

                    min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)

                    if max_val >= threshold:
                        # 对4x/5x太鼓用LAB颜色分类确定真实类型
                        real_type = target_type
                        if target_type in ("4x太鼓", "5x太鼓"):
                            real_type = classify_4x_or_5x_taiko(
                                image, max_loc,
                                template_obj.image.shape[0], template_obj.image.shape[1]
                            )
                        # 4x卡片只用于检测页面有目标，但不加入寄养列表
                        if "4x" not in real_type:
                            current_page_detections.append({
                                "type": real_type,
                                "swipe_count": swipe_count,
                                "area": area_name,
                                "score": max_val,
                                "position": max_loc
                            })
                        else:
                            logger.debug(f"扫描到{real_type}，但不纳入寄养考虑")
            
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
                                else:
                                    logger.warning(f"顶级目标 {target_type} 寄养失败，继续原流程")
                    else:
                        logger.info(f"未找到 {target_type} 的模板对象，继续扫描")
            
            # 检测是否到底（移到扫描后检测，避免第一页就误判）
            if swipe_count > 0 and is_list_at_bottom(image):  # 至少扫描过一页后再检测
                logger.info(f"{area_name}扫描：列表已到底，停止下拉（第{swipe_count+1}页）")
                break

            # 每7次下拉检测一次是否在顶部（说明列表很短，无需继续下拉）
            if swipe_count > 0 and (swipe_count + 1) % 7 == 0 and is_list_at_top(image):
                print(f"[顶部检测] {area_name}扫描：检测到在顶部，停止（第{swipe_count+1}页）")
                logger.info(f"{area_name}扫描：列表在顶部，停止下拉（第{swipe_count+1}页）")
                break
            
            # 检查页面是否完全没有任何寄养目标（而不是仅仅没有符合模式的目标）
            # 这样避免因为模式过滤导致过早停止扫描
            page_has_any_target = False
            all_possible_targets = ["6x太鼓", "5x太鼓", "4x太鼓", "6x斗鱼", "5x斗鱼", "4x斗鱼"]
            for check_type in all_possible_targets:
                check_obj = get_template_by_type(check_type)
                if check_obj and check_obj.find_template_no_click(image):
                    page_has_any_target = True
                    break
            
            # 6种卡片都未检测到时，额外检查jy_6xty模板
            # 识别到jy_6xty说明页面仍有结界卡，可以继续下滑
            if not page_has_any_target and jy_6xty.image is not None:
                if jy_6xty.find_template_no_click(image):
                    page_has_any_target = True
                    logger.info(f"{area_name}扫描：通过jy_6xty检测到仍有结界卡，继续下滑")

            if not page_has_any_target:
                logger.info(f"{area_name}扫描：当前页完全没有任何寄养目标，停止扫描（第{swipe_count+1}页）")
                break
            elif not found_any_in_page:
                logger.info(f"{area_name}扫描：当前页没有符合{oo.mode}模式的目标，继续扫描")
            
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

                # 每7次下拉检测一次是否在顶部（说明列表很短，无需继续下拉）
                if (swipe_count + 1) % 7 == 0 and is_list_at_top():
                    print(f"[顶部检测] {area_name}下拉后：检测到在顶部，停止")
                    logger.info(f"{area_name}下拉后检测到在顶部，停止下拉")
                    break

                # 下拉后立即扫描
                down_image = screenshot()
                if down_image is not None:
                    # 检测xsjujue弹窗
                    if xsjujue.find_template_tupian(down_image):
                        logger.info(f"{area_name}下拉后检测到xsjujue弹窗，点击拒绝")
                        time.sleep(0.5)
                        down_image = screenshot()  # 重新截图
                        if down_image is None:
                            continue
                    # 扫描下拉后的页面
                    for target_type in scan_target_types:
                        template_obj = get_template_by_type(target_type)
                        if template_obj and template_obj.find_template_no_click(down_image):
                            # 记录目标
                            target_info = {
                                "type": target_type,
                                "swipe_count": swipe_count + 1,  # 标记为下一页
                                "area": area_name
                            }
                            # 检查是否已经记录过（避免重复）
                            already_found = any(
                                t["type"] == target_type and 
                                t["swipe_count"] == swipe_count + 1 and 
                                t["area"] == area_name 
                                for t in found_targets
                            )
                            if not already_found:
                                found_targets.append(target_info)
                                logger.info(f"{area_name}下拉后扫描：发现 {target_type}")
                            
                            # 检查是否是顶级目标
                            if target_type in top_targets:
                                logger.info(f"{area_name}下拉后发现顶级目标 {target_type}，立即寄养")
                                
                                # 点击目标
                                if not template_obj.find_template_tupian(down_image):
                                    logger.warning(f"点击 {target_type} 失败，继续扫描")
                                    continue
                                
                                if target_type == "6x太鼓":
                                    # 6x太鼓需要额外确认
                                    time.sleep(1)
                                    confirm_image = screenshot()
                                    if confirm_image is not None:
                                        from module.jiyang.asserts import sure_6xtg
                                        if sure_6xtg.find_template_no_click(confirm_image):
                                            logger.info(f"确认是真正的6x太鼓，执行寄养")
                                            from module.jiyang.jiyang import start
                                            result = start(oo)
                                            if result == 0:
                                                logger.info(f"下拉后6x太鼓寄养成功")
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
                                                logger.warning(f"下拉后6x太鼓寄养失败（坑位被占用）")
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
                                            logger.warning(f"未找到sure_6xtg，不是真正的6x太鼓")
                                else:
                                    # 非6x太鼓，直接执行寄养
                                    from module.jiyang.jiyang import start
                                    result = start(oo)
                                    if result == 0:
                                        logger.info(f"下拉后顶级目标 {target_type} 寄养成功")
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
                                        logger.warning(f"下拉后顶级目标 {target_type} 寄养失败（坑位被占用）")
                                        if not hasattr(oo, '_retry_attempted'):
                                            oo._retry_attempted = False
                                        if not oo._retry_attempted:
                                            logger.info("准备回退重试")
                                            oo._retry_attempted = True
                                            return {
                                                "retry_needed": True,
                                                "all_targets": found_targets
                                            }
                                # 找到顶级目标后停止检测其他
                                break
                
                # 上拉1/4距离
                from module.base.method.adb import swipe_up_quarter
                swipe_up_quarter()
                time.sleep(0.5)  # 等待上拉后画面稳定
                
                # 上拉后再次截图扫描
                quarter_image = screenshot()
                if quarter_image is not None:
                    # 检测xsjujue弹窗
                    if xsjujue.find_template_tupian(quarter_image):
                        logger.info(f"{area_name}上拉后检测到xsjujue弹窗，点击拒绝")
                        time.sleep(0.5)
                        quarter_image = screenshot()  # 重新截图
                        if quarter_image is None:
                            continue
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
            # 无配置时使用默认优先级
            logger.info("自定义优先级无配置，使用默认优先级映射")
            return {
                "6x太鼓": 1,     # 最高优先级
                "6x斗鱼": 2,     # 第二优先级
                "5x太鼓": 3,     # 第三优先级
                "5x斗鱼": 4,     # 第四优先级
                "4x太鼓": 999,   # 不寄养
                "4x斗鱼": 999    # 不寄养
            }
    elif mode in ["勾玉", "勾玉优先"]:
        # 勾玉优先：只寄养太鼓类
        return {
            "6x太鼓": 1, "5x太鼓": 2, "4x太鼓": 3,
            "6x斗鱼": 999, "5x斗鱼": 999, "4x斗鱼": 999  # 斗鱼类不寄养
        }
    elif mode in ["体力", "体力优先"]:
        # 体力优先：只寄养斗鱼类
        return {
            "6x斗鱼": 1, "5x斗鱼": 2, "4x斗鱼": 3,
            "6x太鼓": 999, "5x太鼓": 999, "4x太鼓": 999  # 太鼓类不寄养
        }
    elif mode == "6x太鼓":
        return {
            "6x太鼓": 1, 
            "5x太鼓": 999, "4x太鼓": 999,
            "6x斗鱼": 999, "5x斗鱼": 999, "4x斗鱼": 999
        }
    else:  # 默认：按原有优先级
        return {
            "6x太鼓": 1, "5x太鼓": 2, "4x太鼓": 3,
            "6x斗鱼": 4, "5x斗鱼": 5, "4x斗鱼": 6
        }


def execute_jiyang_from_top_in_area(oo, target_type, target_area, all_targets=None, skip_reset=False):
    """通过区域切换回到顶部，从顶部寻找目标寄养
    
    参数:
        oo: 任务对象
        target_type: 目标类型
        target_area: 目标区域
        all_targets: 所有扫描到的目标列表（用于在当前区域失败后查找其他区域）
        skip_reset: 是否跳过回到顶部的操作（从其他区域切换过来时已在顶部）
    """
    from module.base.method.adb import swipe_down, screenshot
    from module.jiyang.jiyang import start
    from module.jiyang.bottom_detector import is_list_at_bottom, is_list_at_top, reset_bottom_detector
    import time
    
    logger.info(f"执行寄养：{target_type} (位于{target_area})")
    
    # 获取当前模式的顶级目标，用于纠错机制
    custom_config = getattr(oo, 'custom_priority', None)
    top_targets = get_top_priority_targets(oo.mode, custom_config)
    logger.info(f"纠错机制启用，顶级目标: {top_targets}")
    
    # 1. 通过区域切换回到顶部（除非明确跳过）
    if not skip_reset:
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
    else:
        logger.info("已在顶部，直接开始寻找")
    
    # 2. 从顶部开始寻找目标寄养
    max_swipes = 40
    reset_bottom_detector()  # 重置到底检测器
    
    need_extra_delay_after_5x = False  # 初始化5x太鼓验证后的额外延时标记
    
    for swipe_count in range(max_swipes):
        image = screenshot()
        if image is None:
            continue
        
        # 优先检测sure_6xtg（6x太鼓确认图标）
        found_6x, foster_result = check_and_foster_sure_6xtg(image, oo)
        if found_6x:
            if foster_result == 0:
                return 0  # 寄养成功
            else:
                return 1  # 寄养失败
        
        # 检测是否到底
        if is_list_at_bottom(image):
            logger.info(f"执行寄养：列表已到底，未找到 {target_type}（第{swipe_count+1}页）")
            break

        # 每7次下拉检测一次是否在顶部（说明列表很短，无需继续下拉）
        if (swipe_count + 1) % 7 == 0 and is_list_at_top(image):
            print(f"[顶部检测] 执行寄养：检测到在顶部，停止（第{swipe_count+1}页）")
            logger.info(f"执行寄养：列表在顶部，停止下拉（第{swipe_count+1}页）")
            break

        # 纠错机制：如果当前目标不是顶级目标，先检查是否有顶级目标
        if target_type not in top_targets:
            for top_target in top_targets:
                # 使用LAB验证防止4x/5x太鼓灰度混淆，匹配成功直接点击
                if find_target_with_lab_verify(image, top_target, click=True):
                    logger.info(f"纠错机制：寻找{target_type}时发现顶级目标{top_target}，优先寄养顶级目标")

                    # 处理不同类型的顶级目标
                    if top_target == "6x太鼓":
                        logger.info(f"发现6x太鼓，需要额外确认")
                        time.sleep(1)
                        confirm_image = screenshot()
                        if confirm_image is not None:
                            from module.jiyang.asserts import sure_6xtg
                            if sure_6xtg.find_template_no_click(confirm_image):
                                logger.info(f"确认是真正的6x太鼓，执行寄养")
                                if start(oo) == 0:
                                    logger.info("纠错机制：6x太鼓寄养成功")
                                    import module.jiyang.jiyang as jiyang_module
                                    jiyang_module.last_jiyang_target = top_target
                                    return 0
                                else:
                                    logger.warning(f"纠错机制：6x太鼓寄养失败，准备回退重试")
                                    if not hasattr(oo, '_retry_attempted'):
                                        oo._retry_attempted = False
                                    if not oo._retry_attempted:
                                        oo._retry_attempted = True
                                        return 100
                                    else:
                                        return 1
                            else:
                                logger.warning(f"未找到sure_6xtg，不是真正的6x太鼓，继续寻找原目标")
                    else:
                        # 其他顶级目标（如6x斗鱼）直接寄养
                        logger.info(f"发现顶级目标{top_target}，直接执行寄养")
                        if start(oo) == 0:
                            logger.info(f"纠错机制：{top_target}寄养成功")
                            import module.jiyang.jiyang as jiyang_module
                            jiyang_module.last_jiyang_target = top_target
                            return 0
                        else:
                            logger.warning(f"纠错机制：{top_target}寄养失败，准备回退重试")
                            if not hasattr(oo, '_retry_attempted'):
                                oo._retry_attempted = False
                            if not oo._retry_attempted:
                                oo._retry_attempted = True
                                return 100
                            else:
                                return 1
                    break  # 找到一个顶级目标后停止检测其他顶级目标
        
        # 尝试找原定目标（4x/5x太鼓使用LAB验证防止灰度混淆）
        found_target = False

        if find_target_with_lab_verify(image, target_type, click=True):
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
                        if start(oo) == 0:
                            logger.info("6x太鼓寄养成功")
                            import module.jiyang.jiyang as jiyang_module
                            jiyang_module.last_jiyang_target = target_type
                            return 0
                        else:
                            logger.warning(f"6x太鼓寄养失败，准备回退重试")
                            if not hasattr(oo, '_retry_attempted'):
                                oo._retry_attempted = False
                            if not oo._retry_attempted:
                                oo._retry_attempted = True
                                return 100
                            else:
                                return 1
                    else:
                        logger.warning(f"未找到sure_6xtg，这不是真正的6x太鼓，不执行寄养")
                        # 不需要任何操作，继续寻找
            else:
                # 非6x太鼓，直接执行寄养
                found_target = True
                logger.info(f"找到目标 {target_type}，开始寄养")
                if start(oo) == 0:
                    logger.info("寄养成功")
                    import module.jiyang.jiyang as jiyang_module
                    jiyang_module.last_jiyang_target = target_type
                    return 0
                else:
                    logger.warning(f"寄养失败，准备回退重试")
                    if not hasattr(oo, '_retry_attempted'):
                        oo._retry_attempted = False
                    if not oo._retry_attempted:
                        oo._retry_attempted = True
                        return 100
                    else:
                        return 1
        
        # 检查是否有任何寄养目标（扩展检测，使用LAB验证4x/5x太鼓）
        if not found_target:
            # 检测页面是否有任何寄养目标
            any_targets = ["6x太鼓", "5x太鼓", "4x太鼓", "6x斗鱼", "5x斗鱼", "4x斗鱼"]
            has_any_target = False
            for check_type in any_targets:
                if find_target_with_lab_verify(image, check_type, click=False):
                    has_any_target = True
                    break
            
            if not has_any_target:
                logger.info(f"执行寄养：当前页无任何寄养目标，停止寻找（第{swipe_count+1}页）")
                break
                
        # 继续下拉
        if swipe_count < max_swipes - 1:
            swipe_down()
            # 5x太鼓验证后固定等待2.5秒
            time.sleep(2.5)
            # 每7次下拉检测一次是否在顶部（说明列表很短，无需继续下拉）
            if (swipe_count + 1) % 7 == 0 and is_list_at_top():
                print(f"[顶部检测] 5x太鼓验证：检测到在顶部，停止")
                logger.info(f"5x太鼓验证：检测到在顶部，停止下拉")
                break
    
    logger.warning(f"寄养失败：在{target_area}未找到目标 {target_type}")
    
    # 检查是否在其他区域也记录了该目标
    if all_targets:
        other_area = "同区" if target_area == "跨区" else "跨区"
        other_area_targets = [t for t in all_targets if t['type'] == target_type and t['area'] == other_area]
        
        if other_area_targets:
            logger.info(f"在{other_area}也记录了{target_type}，切换到{other_area}继续寻找")
            
            # 切换到其他区域
            if other_area == "跨区":
                switch_to_cross_server()
            else:
                switch_to_same_server()
            
            # 递归调用，在其他区域寻找（不再传递all_targets避免无限递归，且跳过回顶操作）
            return execute_jiyang_from_top_in_area(oo, target_type, other_area, None, skip_reset=True)
        
        # 如果是5x太鼓验证失败，尝试寻找下一个优先级的目标
        if target_type == "5x太鼓":
            logger.info(f"所有5x太鼓验证失败，尝试寻找下一个优先级的目标")
            
            # 获取当前模式的优先级映射
            custom_config = getattr(oo, 'custom_priority', None)
            priority_map = get_priority_map_for_mode(oo.mode, custom_config)
            
            # 获取5x太鼓的优先级
            current_priority = priority_map.get("5x太鼓", 999)
            
            # 找到下一个优先级的目标（优先级数字更大的）
            next_targets = []
            for target in all_targets:
                target_priority = priority_map.get(target['type'], 999)
                # 找优先级比5x太鼓低（数字更大）且不是999（不寄养）的目标
                if target_priority > current_priority and target_priority < 999:
                    next_targets.append((target_priority, target))
            
            if next_targets:
                # 按优先级排序，选择最高优先级的（数字最小的）
                next_targets.sort(key=lambda x: x[0])
                next_target = next_targets[0][1]
                
                logger.info(f"找到下一个优先级目标: {next_target['type']} (优先级{next_targets[0][0]})，位于{next_target['area']}")
                
                # 如果需要切换区域
                if next_target['area'] != target_area:
                    logger.info(f"切换到{next_target['area']}寻找{next_target['type']}")
                    if next_target['area'] == "跨区":
                        switch_to_cross_server()
                    else:
                        switch_to_same_server()
                    # 寻找下一个优先级的目标
                    return execute_jiyang_from_top_in_area(oo, next_target['type'], next_target['area'], all_targets, skip_reset=True)
                else:
                    # 在当前区域寻找下一个优先级的目标
                    logger.info(f"在当前区域{target_area}寻找{next_target['type']}")
                    # 回到顶部重新寻找
                    return execute_jiyang_from_top_in_area(oo, next_target['type'], target_area, all_targets, skip_reset=False)
            else:
                logger.info(f"没有找到比5x太鼓优先级更低的可寄养目标")
    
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


def check_and_foster_sure_6xtg(image, oo):
    """
    检查画面中是否有sure_6xtg（6x太鼓确认图标）
    如果有，立即执行寄养
    
    Args:
        image: 当前截图
        oo: 任务对象
    
    Returns:
        tuple: (是否找到并寄养, 寄养结果) 
               - (True, 0) 找到并寄养成功
               - (True, 1) 找到但寄养失败
               - (False, None) 未找到
    """
    if image is None or oo is None:
        return False, None
    
    from module.jiyang.asserts import sure_6xtg
    from module.jiyang.jiyang import start
    
    # 检测sure_6xtg
    if sure_6xtg.find_template_no_click(image):
        logger.info("检测到sure_6xtg（6x太鼓确认图标），立即执行寄养")
        result = start(oo)
        if result == 0:
            logger.info("6x太鼓寄养成功（通过sure_6xtg检测）")
            import module.jiyang.jiyang as jiyang_module
            jiyang_module.last_jiyang_target = "6x太鼓"
            return True, 0
        else:
            logger.warning("6x太鼓寄养失败（通过sure_6xtg检测）")
            return True, 1
    
    return False, None


def get_template_by_type(target_type):
    """根据类型获取模板对象"""
    from module.jiyang.asserts import tg6x, jy_5xtg, jy_4xtg, dy6x, dy5x, dy4x, tg3x
    
    template_map = {
        "6x太鼓": tg6x,
        "5x太鼓": jy_5xtg,
        "4x太鼓": jy_4xtg,
        "6x斗鱼": dy6x,
        "5x斗鱼": dy5x,
        "4x斗鱼": dy4x
    }
    return template_map.get(target_type)


def find_target_with_lab_verify(image, target_type, click=True):
    """灰度匹配 + LAB颜色验证，确保4x/5x太鼓不被混淆

    对所有目标先做灰度模板匹配；对4x/5x太鼓额外调用
    classify_4x_or_5x_taiko() 确认真实类型与 target_type 一致。

    Args:
        image: 截图（BGR彩色）
        target_type: 要查找的目标类型（如"5x太鼓"）
        click: 匹配成功后是否点击

    Returns:
        bool: 找到且验证通过返回True
    """
    template_obj = get_template_by_type(target_type)
    if template_obj is None or template_obj.image is None:
        return False

    gray_image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    template_gray = cv2.cvtColor(template_obj.image, cv2.COLOR_BGR2GRAY)
    result = cv2.matchTemplate(gray_image, template_gray, cv2.TM_CCOEFF_NORMED)
    threshold = _get_match_threshold(target_type)
    min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)

    if max_val < threshold:
        return False

    # 4x/5x太鼓需要LAB颜色二次确认
    if target_type in ("4x太鼓", "5x太鼓"):
        real_type = classify_4x_or_5x_taiko(
            image, max_loc,
            template_obj.image.shape[0], template_obj.image.shape[1]
        )
        if real_type != target_type:
            logger.info(f"选卡LAB验证: 灰度匹配到{target_type}(分数{max_val:.3f})，但LAB判定为{real_type}，跳过")
            return False
        logger.info(f"选卡LAB验证: 确认为{real_type}(分数{max_val:.3f})")

    if click:
        from module.base.method.adb import tap
        click_x = max_loc[0] + template_obj.image.shape[1] // 2
        click_y = max_loc[1] + template_obj.image.shape[0] // 2
        logger.info(f"点击目标 {target_type} 位置: ({click_x}, {click_y})")
        tap(click_x, click_y)

    return True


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
            # 每7次下拉检测一次是否在顶部（说明列表很短，无需继续下拉）
            if (i + 1) % 7 == 0 and is_list_at_top():
                print(f"[顶部检测] 收集截图：检测到在顶部，停止")
                break
            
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
            "5x太鼓": self._prepare_template(jy_5xtg),
            "4x太鼓": self._prepare_template(jy_4xtg),
            "6x斗鱼": self._prepare_template(dy6x),
            "5x斗鱼": self._prepare_template(dy5x),
            "4x斗鱼": self._prepare_template(dy4x)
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