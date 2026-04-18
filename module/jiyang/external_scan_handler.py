"""
外部API扫码任务处理器
基于新的API流程实现扫码任务逻辑
"""

import time
import requests
import cv2
import io
import json
from datetime import datetime
from typing import Optional, Dict, Any
from functools import wraps
from module.base.logger_manager import logger
from module.base.method.adb import screenshot, tap, screenshot_area
from module.base.utils import generate_normal_point, pull_userdata_id_port
from module.jiyang.jiyang import (
    close_yys, start_yys, start_yys1, start_yys_jian_rong,
    delete_folder_if_exists, adb_delete_folder,
    pull_userdata_id
)


from module.jiyang.asserts import *



def with_timeout_handling(timeout_minutes: int = 30):
    """
    超时处理装饰器
    
    Args:
        timeout_minutes: 超时时间（分钟）
    """
    def decorator(func):
        @wraps(func)
        def wrapper(self, task_id: str, *args, **kwargs):
            start_time = time.time()
            timeout_seconds = timeout_minutes * 60
            
            try:
                # 设置任务开始时间（用于超时检查）
                if not hasattr(self, '_task_start_times'):
                    self._task_start_times = {}
                self._task_start_times[task_id] = start_time
                
                # 执行原函数
                result = func(self, task_id, *args, **kwargs)
                
                # 清理开始时间记录
                if hasattr(self, '_task_start_times') and task_id in self._task_start_times:
                    del self._task_start_times[task_id]
                
                return result
                
            except Exception as e:
                # 检查是否超时
                if time.time() - start_time > timeout_seconds:
                    logger.error(f"⏰ 任务 {task_id} 在 {func.__name__} 阶段超时 ({timeout_minutes}分钟)")
                    try:
                        self._terminate_task(str(task_id), f"超时: {func.__name__} 阶段", force=True)
                    except:
                        pass
                    raise TimeoutError(f"任务超时: {timeout_minutes}分钟")
                else:
                    logger.error(f"任务 {task_id} 在 {func.__name__} 阶段出错: {e}")
                    raise e
        
        return wrapper
    return decorator


class ExternalScanHandler:
    """外部API扫码任务处理器"""
    
    def __init__(self, admin_code: str = "a1e6b41730c14a34", base_url: str = "http://122.51.151.73", device_id: str = None, group_key: str = None):
        self.admin_code = admin_code
        self.base_url = base_url if base_url.startswith('http') else f"http://{base_url}"
        self.device_id = device_id or self._get_scanner_device_id()
        self.group_key = group_key  # 分组标识，用于任务分流
        self.current_task = None
        self.running = False
        
        # 记录分组信息
        if self.group_key:
            logger.info(f"📁 扫码任务使用分组: {self.group_key}")
        else:
            logger.info("📋 扫码任务未使用分组，将获取全部任务")
    
    def _get_scanner_device_id(self) -> str:
        """获取扫码模拟器的设备ID"""
        try:
            import json
            config_file = "C:/data/config/multi_emulator_config.json"
            
            with open(config_file, 'r', encoding='utf-8') as f:
                config = json.load(f)
            
            # 从emulators配置中找到类型为'scan'的模拟器
            emulators = config.get('emulators', [])
            for emulator in emulators:
                if emulator.get('type') == 'scan' and emulator.get('enabled', False):
                    scanner_device = emulator.get('adb_port', '127.0.0.1:16416')
                    logger.info(f"找到扫码模拟器: {emulator.get('name')} ({scanner_device})")
                    return scanner_device
            
            # 如果没有找到扫码模拟器，使用默认值
            logger.warning("未找到启用的扫码模拟器，使用默认端口")
            return "127.0.0.1:16416"
            
        except Exception as e:
            logger.warning(f"读取多模拟器配置失败，使用默认值: {e}")
            return "127.0.0.1:16416"
    
    def _extract_port_from_device_id(self, device_id: str) -> str:
        """从设备ID中提取端口号"""
        try:
            if ':' in device_id:
                return device_id.split(':')[-1]
            else:
                # 如果没有端口号，返回默认端口
                return "16416"
        except Exception as e:
            logger.warning(f"提取端口号失败: {e}")
            return "16416"

    def _delete_scanner_folder(self):
        """删除扫码模拟器的游戏缓存文件夹"""
        try:
            # 使用完整的设备ID（包含IP和端口）
            logger.debug(f"正在清理扫码模拟器 {self.device_id} 的缓存数据")
            
            # 尝试导入带端口参数的删除函数
            try:
                from module.base.utils import adb_delete_folder_by_port
                adb_delete_folder_by_port(self.device_id)
                logger.debug(f"✅ 使用端口特定方法清理 {self.device_id} 的缓存")
            except ImportError:
                # 如果没有按端口删除的函数，使用通用删除函数
                logger.debug("按端口删除函数不存在，使用通用删除方法")
                from module.base.utils import adb_delete_folder
                adb_delete_folder(self.device_id)
            except Exception as e:
                logger.warning(f"清理扫码模拟器缓存时出错: {e}")
                
        except Exception as e:
            logger.error(f"清理扫码模拟器缓存失败: {e}")
    
    def _start_scanner_game(self):
        """启动扫码模拟器的阴阳师游戏"""
        try:
            # 获取扫码模拟器的端口号
            port = self._extract_port_from_device_id(self.device_id)
            logger.debug(f"正在启动扫码模拟器端口 {port} 的游戏")
            
            # 尝试导入带端口参数的启动函数
            try:
                from module.base.utils import load_variables_from_txt
                config = load_variables_from_txt()
                jianrongstart = config.get('jianrongstart', '否')
                startyys_type = config.get('startyys_type', '0')
                
                # 尝试使用按端口启动的函数
                if jianrongstart == "是":
                    logger.info("使用兼容模式启动扫码模拟器")
                    try:
                        from module.jiyang.jiyang import start_yys_jian_rong_by_port
                        start_yys_jian_rong_by_port(port)
                    except ImportError:
                        from module.jiyang.jiyang import start_yys_jian_rong
                        start_yys_jian_rong()
                elif startyys_type == '1':
                    logger.info("使用模式1启动扫码模拟器")
                    try:
                        from module.jiyang.jiyang import start_yys1_by_port
                        start_yys1_by_port(port)
                    except ImportError:
                        from module.jiyang.jiyang import start_yys1
                        start_yys1()
                else:
                    logger.info("使用默认模式启动扫码模拟器")
                    try:
                        from module.jiyang.jiyang import start_yys_jian_rong_by_port
                        start_yys_jian_rong_by_port(port)
                    except ImportError:
                        from module.jiyang.jiyang import start_yys
                        start_yys()
                        
            except Exception as e:
                logger.warning(f"启动扫码模拟器游戏时出错: {e}")
                # 作为备用方案，使用通用启动函数
                from module.base.utils import load_variables_from_txt
                from module.jiyang.jiyang import start_yys, start_yys1, start_yys_jian_rong
                
                config = load_variables_from_txt()
                jianrongstart = config.get('jianrongstart', '否')
                startyys_type = config.get('startyys_type', '0')
                
                if jianrongstart == "是":
                    start_yys_jian_rong()
                elif startyys_type == '1':
                    start_yys1()
                else:
                    start_yys()
                    
        except Exception as e:
            logger.error(f"启动扫码模拟器游戏失败: {e}")
            raise
    
    def run_scan_loop(self):
        """运行扫码任务循环"""
        logger.info("🚀 启动外部扫码任务处理器")
        logger.info(f"📱 使用扫码设备: {self.device_id}")
        logger.info(f"🌐 服务器地址: {self.base_url}")
        self.running = True
        
        while self.running:
            try:
                # 1. 获取下一个扫码任务
                task = self._get_next_scan_task()
                
                if task:
                    task_id = task.get('id', 'unknown')
                    logger.info(f"📋 获取到扫码任务: {task_id}")
                    self.current_task = task
                    
                    # 直接处理扫码任务，不检查重试
                    success = self._process_scan_task(task)
                    
                    if success:
                        logger.info("✅ 扫码任务处理成功")
                    else:
                        logger.error("❌ 扫码任务处理失败")
                        # 任务失败时调用终止API，使用具体的失败原因
                        try:
                            failure_reason = getattr(self, 'failure_reason', None) or "任务处理失败"
                            self._terminate_task(str(task_id), failure_reason, force=True)
                            logger.info(f"已通知服务器任务 {task_id} 失败: {failure_reason}")
                        except Exception as terminate_error:
                            logger.error(f"通知服务器失败状态时出错: {terminate_error}")
                else:
                    # 没有任务，等待5秒后重试
                    logger.debug("⏳ 暂无扫码任务，等待中...")
                    time.sleep(5)
                    
            except Exception as e:
                logger.error(f"💥 扫码任务循环出错: {e}")
                import traceback
                traceback.print_exc()
                time.sleep(10)  # 出错后等待10秒再重试
        
        logger.info("🛑 扫码任务处理器已停止")
    
    def stop(self):
        """停止扫码任务循环"""
        self.running = False
    
    def _get_next_scan_task(self) -> Optional[Dict]:
        """获取下一个扫码任务"""
        try:
            url = f"{self.base_url}/api/scan-tasks/acquire/"
            data = {
                "admin_code": self.admin_code,
                "group_key": self.group_key  # 可选：用于分流
            }
            
            # 如果没有group_key，不传这个字段
            if not self.group_key:
                data.pop("group_key", None)
            
            # 详细日志：输出原始请求数据
            logger.info("=" * 60)
            logger.info("📤 扫码任务获取API请求详情:")
            logger.info(f"  URL: {url}")
            logger.info(f"  Method: POST")
            logger.info(f"  Headers: Content-Type: application/json")
            logger.info(f"  Request Body (原始数据):")
            logger.info(f"    {json.dumps(data, ensure_ascii=False, indent=4)}")
            logger.info("=" * 60)
            
            logger.debug(f"请求扫码任务，参数: {data}")
            response = requests.post(url, json=data, timeout=10)
            
            # 记录响应信息
            logger.info("📥 扫码任务获取API响应:")
            logger.info(f"  Status Code: {response.status_code}")
            
            if response.status_code == 200:
                result = response.json()
                logger.info(f"  Response Body: {json.dumps(result, ensure_ascii=False, indent=4)}")
                
                if result.get('success'):
                    task_data = result['task']
                    logger.info(f"✅ 获取到扫码任务: ID={task_data.get('id')}")
                    return task_data
                else:
                    logger.warning(f"⚠️ 扫码任务获取失败: {result.get('error', '未知错误')}")
                    return None
            elif response.status_code == 404:
                # 没有待处理任务
                logger.info("  Response: 404 - 暂无扫码任务")
                logger.debug("暂无扫码任务")
                return None
            else:
                logger.warning(f"❌ 获取扫码任务失败: {response.status_code}")
                logger.warning(f"  Response Body: {response.text}")
                return None
                
        except requests.RequestException as e:
            logger.error(f"获取扫码任务网络错误: {e}")
        
        return None
    
    def _process_scan_task(self, task: Dict) -> bool:
        """处理单个扫码任务"""
        task_id = task.get('id')
        user_info = task.get('user_info', {})
        
        logger.info(f"🎯 开始处理扫码任务 {task_id}")
        logger.debug(f"任务ID类型: {type(task_id)}, 值: {repr(task_id)}")
        logger.info(f"👤 用户信息: {user_info.get('username', 'unknown')}")
        logger.debug(f"完整任务数据: {task}")
        
        # 存储失败原因
        self.failure_reason = None
        
        try:
            # 阶段1: 启动游戏和寻找二维码
            if not self._check_task_status(task_id):
                self.failure_reason = "任务已被取消"
                return False
            if not self._start_game_and_find_qr(task_id):
                self.failure_reason = self.failure_reason or "启动游戏或寻找二维码失败"
                return False
            
            # 阶段2: 上传二维码并等待用户扫码
            if not self._check_task_status(task_id):
                self.failure_reason = "任务已被取消"
                return False
            if not self._upload_qr_and_wait_scan(task_id):
                self.failure_reason = self.failure_reason or "上传二维码或等待扫码失败"
                return False
            
            # 阶段3: 询问用户平台选择
            if not self._check_task_status(task_id):
                self.failure_reason = "任务已被取消"
                return False
            if not self._ask_platform_selection(task_id):
                self.failure_reason = self.failure_reason or "询问平台选择失败"
                return False
            
            # 阶段4: 等待平台选择并执行操作
            if not self._check_task_status(task_id):
                self.failure_reason = "任务已被取消"
                return False
            if not self._wait_platform_and_execute(task_id):
                self.failure_reason = self.failure_reason or "等待平台选择或执行操作失败"
                return False
            
            # 阶段5: 新的选区和角色选择流程已在_execute_platform_operations中处理
            # 这里不再需要持续截图
            
            # 阶段6: 拉取数据并完成任务（用户已确认完成，不需要再检查任务状态）
            if not self._complete_task(task_id):
                self.failure_reason = self.failure_reason or "完成任务失败"
                return False
            
            return True
            
        except Exception as e:
            logger.error(f"💥 处理扫码任务 {task_id} 出错: {e}")
            import traceback
            traceback.print_exc()
            
            # 尝试终止任务并清理资源
            try:
                error_reason = f"处理异常: {str(e)}"
                self._terminate_task(str(task_id), error_reason, force=True)
                logger.info(f"已终止异常任务 {task_id}: {error_reason}")
            except Exception as terminate_error:
                logger.error(f"终止任务失败: {terminate_error}")
            
            # 处理失败时关闭游戏
            logger.info("🎮 处理失败，关闭游戏...")
            try:
                close_yys()
            except Exception as close_error:
                logger.error(f"关闭游戏失败: {close_error}")
            
            return False
        
    
    def _start_game_and_find_qr(self, task_id: str) -> bool:
        """启动游戏并寻找二维码"""
        logger.info("🎮 启动游戏并寻找二维码")
        
        try:
            # 导入需要的函数
            from module.base.method.adb import check_yys_running, close_yys, start_yys, start_yys1, start_yys_jian_rong
            from module.base.utils import load_variables_from_txt, adb_delete_folder
            
            # 检测阴阳师是否已启动
            logger.info("🔍 检测阴阳师是否已启动...")
            if check_yys_running():
                logger.info("🎮 检测到阴阳师已运行，正在关闭...")
                close_yys()
                time.sleep(2)  # 等待关闭完成
                logger.info("✅ 阴阳师已关闭")
            else:
                logger.info("ℹ️ 阴阳师未运行")
            
            # 删除扫码模拟器的缓存数据
            logger.info("🧹 清理扫码模拟器的游戏缓存数据...")
            self._delete_scanner_folder()
            time.sleep(1)  # 等待清理完成
            logger.info("✅ 扫码模拟器缓存数据清理完成")
            
            # 启动扫码模拟器的游戏
            logger.info("🚀 正在启动扫码模拟器的阴阳师...")
            self._start_scanner_game()
            
            # 等待游戏启动
            logger.info("⏳ 等待游戏启动完成...")
            time.sleep(5)
            
            # 启动后检查任务状态
            if not self._check_task_status(task_id):
                logger.warning("任务已被取消或过期，停止执行")
                self.failure_reason = "任务已被取消"
                return False
            
            # 寻找登录入口
            if not self._find_login_entry(task_id):
                logger.error("❌ 未找到登录入口")
                self.failure_reason = "未找到登录入口"
                return False
            
            # 检测二维码
            qr_image = self._detect_and_capture_qr(task_id)
            if qr_image is None:
                logger.error("❌ 未检测到二维码")
                self.failure_reason = "未检测到二维码"
                return False
            
            # 暂存二维码图片
            self.qr_image = qr_image
            return True
            
        except Exception as e:
            logger.error(f"启动游戏和寻找二维码失败: {e}")
            return False
    
    def _find_login_entry(self, task_id: str = None, max_attempts: int = 60) -> bool:
        """寻找登录入口 - 增加超时时间"""
        logger.info("🔍 寻找登录入口（最多等待3分钟）")
        
        for attempt in range(max_attempts):
            try:
                # 每10次检查一次任务状态
                if task_id and attempt > 0 and attempt % 10 == 0:
                    if not self._check_task_status(task_id):
                        logger.warning("任务已被取消或过期，停止寻找登录入口")
                        return False
                    logger.info(f"⏳ 寻找登录入口进度: {attempt}/{max_attempts}")
                
                image = screenshot()
                if image is None:
                    logger.debug(f"截图失败，重试 ({attempt + 1}/{max_attempts})")
                    time.sleep(1)
                    continue
                
                # 寻找樱之华图标
                if hasattr(ying, 'appeear_on') and ying.appeear_on(image, queue=set()):
                    logger.info("📍 检测到樱之华图标，点击")
                    points = generate_normal_point(50, 270, 60, 500)
                    tap(points[0], points[1])
                    time.sleep(2)  # 增加等待时间
                    continue
                
                # 寻找网易图标
                if hasattr(wy, 'appeear_on') and wy.appeear_on(image, queue=set()):
                    points = generate_normal_point(571, 263, 580, 270)
                    tap(points[0], points[1])
                    logger.info("✅ 找到网易图标，点击扫码")
                    time.sleep(3)  # 增加等待时间
                    return True
                
                # 处理其他弹窗
                if hasattr(cha3, 'appeear_on_then_click') and cha3.appeear_on_then_click(image, queue=set()):
                    logger.debug("关闭弹窗")
                    time.sleep(1)
                    continue

                # 找同意按钮
                if attempt % 5 == 0:  # 每5次尝试输出一次
                    logger.debug("查找同意按钮...")
                    
                if saoma_ac.appeear_on_then_click(image, queue=set()):
                    logger.info("✅ 点击同意协议")
                    time.sleep(2)
                    continue
                    
                if hasattr(accept1, 'appeear_on_then_click') and accept1.appeear_on_then_click(image, queue=set()):
                    logger.debug("点击accept1")
                    time.sleep(1)
                    continue
                
                if hasattr(accept, 'appeear_on_then_click') and accept.appeear_on_then_click(image, queue=set()):
                    logger.debug("点击accept")
                    time.sleep(1)
                    continue
                
                # 随机点击（减少频率）
                if attempt % 3 == 0:  # 每3次尝试才随机点击一次
                    points = generate_normal_point(500, 250, 860, 300)
                    tap(points[0], points[1])
                    logger.debug(f"随机点击: ({points[0]}, {points[1]})")
                
                time.sleep(3)  # 增加每次循环的等待时间
                
            except Exception as e:
                logger.error(f"寻找登录入口出错: {e}")
                time.sleep(2)
        
        logger.error(f"❌ 未找到登录入口（尝试了{max_attempts}次）")
        return False
    
    def _detect_and_capture_qr(self, task_id: str = None, max_attempts: int = 60) -> Optional[Any]:
        """检测并捕获二维码"""
        logger.info("📱 开始检测二维码（最多等待3分钟）")
        
        for attempt in range(max_attempts):
            try:
                # 每10次检查一次任务状态
                if task_id and attempt > 0 and attempt % 10 == 0:
                    if not self._check_task_status(task_id):
                        logger.warning("任务已被取消或过期，停止检测二维码")
                        return None
                    logger.info(f"⏳ 检测二维码进度: {attempt}/{max_attempts}")
                
                img = screenshot()
                if img is None:
                    logger.warning("截图返回为空，重试...")
                    time.sleep(2)  # 增加等待时间
                    continue
                
                # 处理可能的弹窗（降低检测频率）
                if attempt % 3 == 0:  # 每3次才检测一次弹窗
                    if hasattr(ac, 'appeear_on_then_click') and ac.appeear_on_then_click(img, queue=set()):
                        logger.debug("处理弹窗")
                        time.sleep(2)  # 点击后等待
                        continue
                
                # 检测二维码
                qr_detected = self._is_qr_code_present(img)
                
                if qr_detected:
                    logger.info("✅ 检测到二维码，等待界面稳定...")
                    time.sleep(3)  # 等待3秒让二维码完全加载和稳定
                    
                    # 重新截图获取稳定的二维码图像
                    logger.debug("重新截图获取稳定的二维码")
                    final_img = screenshot()
                    if final_img is not None:
                        # 保存最终的二维码截图用于调试
                        try:
                            import os
                            debug_dir = "C:/data/debug_images"
                            os.makedirs(debug_dir, exist_ok=True)
                            final_path = f"{debug_dir}/final_qr_code.png"
                            cv2.imwrite(final_path, final_img)
                            logger.debug(f"最终二维码截图已保存: {final_path}")
                        except Exception as e:
                            logger.debug(f"保存最终截图失败: {e}")
                        
                        logger.info("✅ 二维码截图已准备完成") 
                        return final_img
                    else:
                        logger.warning("重新截图失败，使用原始截图")
                        return img
                
                # 重要：增加循环延迟，避免过快检测
                time.sleep(3)  # 每次循环等待3秒
                
            except Exception as e:
                logger.error(f"二维码检测出错: {e}")
                import traceback
                traceback.print_exc()
                time.sleep(1)
        
        logger.error(f"❌ 经过{max_attempts}次尝试未检测到二维码")
        return None
    
    def _is_qr_code_present(self, image) -> bool:
        """改进的二维码检测"""
        try:
            if image is None:
                logger.warning("二维码检测：图像为空")
                return False
                
            logger.debug(f"二维码检测：开始处理图像，尺寸: {image.shape}")
            
            # 转换为灰度图
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            logger.debug("二维码检测：灰度转换完成")
            
            # 二值化处理
            _, binary = cv2.threshold(gray, 127, 255, cv2.THRESH_BINARY)
            logger.debug("二值化处理完成")
            
            # 计算黑白像素比例
            total_pixels = binary.shape[0] * binary.shape[1]
            white_pixels = cv2.countNonZero(binary)
            black_pixels = total_pixels - white_pixels
            
            if max(white_pixels, black_pixels) == 0:
                logger.debug("二维码检测：图像像素异常")
                return False
            
            ratio = min(white_pixels, black_pixels) / max(white_pixels, black_pixels)
            logger.debug(f"二维码检测：黑白像素比例 = {ratio:.3f}")
            
            # 更宽松的检测条件
            qr_detected = 0.2 < ratio < 0.8
            logger.debug(f"二维码检测：基于比例的结果 = {qr_detected}")
            
            # 额外检测：寻找二维码特征区域
            if not qr_detected:
                # 尝试检测二维码的角落标记
                contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                square_contours = 0
                
                for contour in contours:
                    # 检查轮廓是否接近正方形
                    approx = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
                    if len(approx) == 4:
                        area = cv2.contourArea(contour)
                        if 100 < area < 10000:  # 合理的面积范围
                            square_contours += 1
                
                logger.debug(f"二维码检测：找到{square_contours}个正方形轮廓")
                
                # 如果找到3个或更多正方形，可能是二维码
                if square_contours >= 3:
                    qr_detected = True
                    logger.debug("二维码检测：基于轮廓特征判断为二维码")
            
            return qr_detected
            
        except Exception as e:
            logger.error(f"二维码检测出错: {e}")
            return False
    
    @with_timeout_handling(timeout_minutes=10)
    def _upload_qr_and_wait_scan(self, task_id: str) -> bool:
        """上传二维码并等待用户扫码"""
        logger.info("📤 上传二维码截图")
        
        try:
            # 更新步骤状态为显示二维码
            self._update_step(task_id, "show_qr", timeout_minutes=10)
            
            # 上传二维码截图
            if not self._upload_image(task_id, self.qr_image, "二维码截图", "show_qr"):
                return False
            
            logger.info("⏳ 等待用户扫码...")
            
            # 等待用户扫码完成（通过任务状态变化判断）
            max_wait_time = 300  # 5分钟
            start_time = time.time()
            
            while time.time() - start_time < max_wait_time:
                # 检查任务状态，如果任务死掉或过期则退出
                if not self._check_task_status(task_id):
                    return False
                
                task_info = self._get_task_info(task_id)
                if task_info:
                    current_step = task_info.get('current_step', '')
                    status = task_info.get('status', '')
                    logger.debug(f"等待扫码检查 - current_step: {current_step}, status: {status}")
                    
                    # 检查是否已扫码（根据current_step判断）
                    if current_step == 'scanned':
                        logger.info("✅ 用户已完成扫码")
                        
                        # 扫码完成后，检查是否出现风险验证
                        logger.debug("检查是否出现风险验证...")
                        try:
                            # 等待1秒让界面稳定，然后截图检查风险验证
                            time.sleep(1)
                            risk_check_img = screenshot()
                            if risk_check_img is not None and self._check_risk_verification(risk_check_img):
                                logger.error("❌ 扫码完成后检测到风险验证")
                                # 发送消息通知用户
                                message = "扫码完成后检测到风险验证界面，需要联系管理员手动处理验证。任务将自动退出。"
                                self._send_message_to_user(str(task_id), message)
                                return False  # 退出扫码任务
                        except Exception as e:
                            logger.error(f"风险验证检查出错: {e}")
                        
                        return True
                
                time.sleep(3)  # 每3秒检查一次
            
            logger.error("❌ 等待用户扫码超时")
            return False
            
        except Exception as e:
            logger.error(f"上传二维码和等待扫码失败: {e}")
            return False
    
    def _ask_platform_selection(self, task_id: str) -> bool:
        """询问用户平台选择"""
        logger.info("📱 询问用户平台选择")
        
        try:
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/step/"
            data = {
                "step": "waiting_platform",
                "timeout_minutes": 10
            }
            
            response = requests.post(url, json=data, timeout=10)
            
            if response.status_code == 200:
                logger.info("✅ 平台选择步骤已启动")
                return True
            else:
                logger.error(f"启动平台选择失败: {response.status_code} {response.text}")
                return False
                
        except Exception as e:
            logger.error(f"询问平台选择失败: {e}")
            return False
    
    @with_timeout_handling(timeout_minutes=15)
    def _wait_platform_and_execute(self, task_id: str) -> bool:
        """等待平台选择并执行相应操作"""
        logger.info("⏳ 等待用户选择平台")
        
        try:
            # 等待用户选择平台
            max_wait_time = 600  # 10分钟
            start_time = time.time()
            
            while time.time() - start_time < max_wait_time:
                # 检查任务状态，如果任务死掉或过期则退出
                if not self._check_task_status(task_id):
                    return False
                
                task_info = self._get_task_info(task_id)
                if task_info:
                    current_step = task_info.get('current_step', '')
                    status = task_info.get('status', '')
                    logger.debug(f"等待平台选择检查 - current_step: {current_step}, status: {status}")
                    
                    # 检查是否已选择平台（根据current_step判断）
                    if current_step == 'platform_selected':
                        platform = task_info.get('user_selections', {}).get('platform')
                        logger.debug(f"获取到的平台选择: {platform}")
                        logger.debug(f"用户选择数据: {task_info.get('user_selections', {})}")
                        
                        if platform:
                            logger.info(f"✅ 用户选择了平台: {platform}")
                            
                            # 执行平台相关操作
                            return self._execute_platform_operations(platform, task_id)
                        else:
                            logger.warning("平台已选择但未获取到具体平台信息，继续等待...")
                
                time.sleep(3)
            
            logger.error("❌ 等待平台选择超时")
            return False
            
        except Exception as e:
            logger.error(f"等待平台选择失败: {e}")
            return False
    
    def _execute_platform_operations(self, platform: str, task_id: str) -> bool:
        """执行平台相关操作"""
        logger.info(f"🔄 执行{platform}平台操作")
        
        try:
            max_attempts = 20
            platform_selected = False
            
            for attempt in range(max_attempts):
                logger.debug(f"平台操作尝试 {attempt + 1}/{max_attempts}")
                
                img = screenshot()
                if img is None:
                    logger.warning("截图失败，重试...")
                    continue
                
                # 根据平台选择操作
                if not platform_selected:
                    logger.debug("尝试选择平台...")
                    if platform.lower() == 'android':
                        if hasattr(anzhuo, 'appeear_on_then_click') and anzhuo.appeear_on_then_click(img, queue=set()):
                            logger.info("✅ 选择了Android平台")
                            platform_selected = True
                            time.sleep(3)
                            continue
                    else:  # iOS
                        if hasattr(ios, 'appeear_on_then_click') and ios.appeear_on_then_click(img, queue=set()):
                            logger.info("✅ 选择了iOS平台")
                            platform_selected = True
                            time.sleep(3)
                            continue
                else:
                    logger.debug("平台已选择，检查后续界面...")
                
                # 平台选择后，检查是否有cha3需要点击
                if hasattr(cha3, 'appeear_on_then_click') and cha3.appeear_on_then_click(img, queue=set()):
                    logger.info("✅ 检测到cha3，已点击处理")
                    time.sleep(2)
                    continue
                
                # 检查是否有enter1标识（表示平台选择已完成）
                if hasattr(enter1, 'appeear_on') and enter1.appeear_on(img, queue=set()):
                    logger.info("✅ 检测到enter1，平台选择已完成，进入选区流程")
                    platform_selected = True  # 设置标志
                    time.sleep(2)
                    return self._handle_region_selection_new(task_id)  # 进入下一步
                
                # 平台选择完成后，进入新的选区流程
                if platform_selected:
                    logger.info("✅ 平台选择已完成，进入选区流程")
                    return self._handle_region_selection_new(task_id)
                
                logger.debug(f"第{attempt + 1}次尝试未检测到任何目标，继续...")
                time.sleep(1)
            
            logger.error("❌ 平台操作执行失败：超过最大尝试次数")
            return False
            
        except Exception as e:
            logger.error(f"执行平台操作失败: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def _handle_region_selection(self) -> bool:
        """处理选区操作"""
        logger.info("🌏 开始处理选区选择")
        logger.info("📍 _handle_region_selection 方法已被调用")
        
        try:
            # 等待界面稳定
            logger.debug("等待界面稳定2秒...")
            time.sleep(2)
            
            # # 根据之前的逻辑点击选区位置
            # from module.base.utils import generate_normal_point
            # # 使用与现有代码相同的选区点击坐标
            # points = generate_normal_point(355, 294, 455, 334)
            # tap(points[0], points[1])
            # logger.info(f"✅ 已点击选区位置: ({points[0]}, {points[1]})")
            
            # # 等待界面响应
            # time.sleep(3)
            
            # 直接截图获取当前选区界面，等待用户在图片上标点
            logger.debug("准备截取选区界面...")
            region_screenshot = screenshot()
            if region_screenshot is None:
                logger.error("❌ 获取选区截图失败")
                logger.info("🔄 尝试重新截图...")
                time.sleep(1)
                region_screenshot = screenshot()
                if region_screenshot is None:
                    logger.error("❌ 重试截图仍然失败")
                    logger.info("🎮 截图失败，关闭游戏...")
                    try:
                        close_yys()
                    except Exception as close_error:
                        logger.error(f"关闭游戏失败: {close_error}")
                    return False
                else:
                    logger.info("✅ 重试截图成功")
            
            # 暂存区域截图用于后续上传
            self.region_image = region_screenshot
            logger.info("✅ 选区界面截图已准备完成")
            return True
            
        except Exception as e:
            logger.error(f"处理选区选择失败: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def _handle_region_selection_new(self, task_id: str) -> bool:
        """处理新的选区流程 - 改进版本支持4个选区"""
        logger.info("🌏 开始新的选区流程")
        
        try:
            # 阶段1: 检测enter2并点击(490, 397)进入选区界面，等待ying出现
            logger.info("📍 阶段1: 检测enter2并点击进入选区界面")
            max_attempts = 30
            ying_found = False
            
            for attempt in range(max_attempts):
                # 每5次检查一次任务状态
                if attempt > 0 and attempt % 5 == 0:
                    if not self._check_task_status(task_id):
                        logger.warning("任务已被取消或过期，退出选区流程")
                        return False
                
                img = screenshot()
                if img is None:
                    logger.warning("截图失败，重试...")
                    time.sleep(1)
                    continue
                
                # 检测ying是否已经出现（表示已进入选区界面）
                if ying.appeear_on(img, queue=set()):
                    logger.info("✅ 检测到ying出现，已进入选区界面")
                    ying_found = True
                    break
                
                # 检测enter2并点击固定坐标(490, 397)进入选区
                if enter2.appeear_on(img, queue=set()):
                    logger.info("检测到enter2，点击(490, 397)进入选区界面")
                    tap(490, 397)  # 修正坐标
                    time.sleep(2)
                    continue
                
                time.sleep(1)
            
            if not ying_found:
                logger.error("❌ 未能检测到ying出现")
                return False
            
            # 阶段2: 点击ying(236, 444)显示选区列表
            logger.info("📍 阶段2: 点击ying显示选区列表")
            tap(236, 444)  # 修正ying点击坐标
            time.sleep(2)  # 等待2秒让界面稳定
            
            # 截图选区界面
            img = screenshot()
            if img is None:
                logger.error("❌ 截图失败")
                return False
            
            # 上传选区界面截图供用户选择
            if not self._upload_image(task_id, img, "选区列表界面", "region_selection"):
                logger.error("❌ 上传选区截图失败")
                return False
            
            # 等待用户选择选区 (1-4)
            logger.info("⏳ 等待用户选择选区 (1-4)...")
            region_choice = self._get_user_region_choice(task_id)
            if region_choice is None:
                logger.error("❌ 获取用户选区选择失败")
                return False
            
            logger.info(f"✅ 用户选择了选区: {region_choice}")
            
            # 定义选区坐标映射
            region_coordinates = {
                1: (230, 391),  # 选区1坐标
                2: (390, 396),  # 选区2坐标
                3: (549, 395),  # 选区3坐标
                4: (693, 390)   # 选区4坐标
            }
            
            # 根据用户选择点击对应坐标
            if region_choice in region_coordinates:
                x, y = region_coordinates[region_choice]
                logger.info(f"点击选区{region_choice}: ({x}, {y})")
                tap(x, y)
            else:
                logger.warning(f"未知的选区选择: {region_choice}，使用默认选区1")
                tap(230, 391)
            
            time.sleep(3)
            
            # 阶段3: 等待enter2再次出现，点击(491, 455)进入游戏
            logger.info("📍 阶段3: 等待enter2再次出现，点击进入游戏")
            enter2_found = False
            for attempt in range(20):
                # 每5次检查一次任务状态
                if attempt > 0 and attempt % 5 == 0:
                    if not self._check_task_status(task_id):
                        logger.warning("任务已被取消或过期，退出选区流程")
                        return False
                
                img = screenshot()
                if img is None:
                    time.sleep(1)
                    continue
                
                if enter2.appeear_on(img, queue=set()):
                    logger.info("✅ enter2再次出现，点击(491, 455)进入游戏")
                    enter2_found = True
                    tap(491, 455)  # 修正为进入游戏的坐标
                    time.sleep(3)
                    break
                
                time.sleep(1)
            
            if not enter2_found:
                logger.warning("⚠️ 未检测到enter2再次出现，但继续流程")
            
            # 更新状态为region_selected - 选区已完成，等待检查是否需要角色
            logger.info("📊 更新状态: region_selected")
            self._update_step(task_id, "region_selected", timeout_minutes=5)
            
            # 阶段4: 检测tag_enter决定是否需要角色选择
            logger.info("📍 阶段4: 检测是否需要角色选择")
            return self._check_and_handle_role_selection(task_id)
            
        except Exception as e:
            logger.error(f"处理新选区流程失败: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def _check_and_handle_role_selection(self, task_id: str) -> bool:
        """检测tag_enter并处理角色选择"""
        logger.info("🎭 检测是否出现tag_enter（角色选择）")
        
        try:
            # 等待并检测tag_enter（10秒超时）
            tag_enter_found = False
            start_time = time.time()
            timeout = 10  # 10秒超时
            last_check = 0
            
            while time.time() - start_time < timeout:
                # 每3秒检查一次任务状态
                current_time = time.time()
                if current_time - last_check >= 3:
                    if not self._check_task_status(task_id):
                        logger.warning("任务已被取消或过期，退出角色选择")
                        return False
                    last_check = current_time
                
                img = screenshot()
                if img is None:
                    time.sleep(1)
                    continue
                
                if tag_enter.appeear_on(img, queue=set()):
                    logger.info("✅ 检测到tag_enter，需要角色选择")
                    tag_enter_found = True
                    break
                
                time.sleep(1)
            
            if not tag_enter_found:
                logger.info("✅ 未检测到tag_enter，无需角色选择，直接等待用户确认完成")
                # 更新状态为no_role_needed - 不需要角色选择，可以直接完成
                logger.info("📊 更新状态: no_role_needed")
                self._update_step(task_id, "no_role_needed", timeout_minutes=5)
                return self._wait_for_user_completion(task_id)
            
            # 需要角色选择，更新状态为waiting_role_choice
            logger.info("📊 更新状态: waiting_role_choice")
            self._update_step(task_id, "waiting_role_choice", timeout_minutes=10)
            
            # 上传角色选择界面截图
            logger.info("📸 上传角色选择界面")
            if not self._upload_image(task_id, img, "角色选择界面", "role_selection"):
                logger.error("❌ 上传角色选择截图失败")
                return False
            
            # 获取用户的角色选择
            logger.info("⏳ 等待用户选择角色...")
            role_choice = self._get_user_role_choice(task_id)
            if role_choice is None:
                logger.error("❌ 获取用户角色选择失败")
                return False
            
            logger.info(f"✅ 用户选择了角色: {role_choice}")
            
            # 根据用户选择点击对应坐标
            if role_choice == 1:
                logger.info("点击角色1: (191, 124)")
                tap(191, 124)
            elif role_choice == 2:
                logger.info("点击角色2: (167, 230)")
                tap(167, 230)
            elif role_choice == 3:
                logger.info("点击角色3: (161, 309)")
                tap(161, 309)
            elif role_choice == 4:
                logger.info("点击角色4: (214, 417)")
                tap(214, 417)
            else:
                logger.warning(f"未知的角色选择: {role_choice}，使用默认角色1")
                tap(191, 124)
            
            time.sleep(3)
            
            # 处理tag_enter消失
            logger.info("📍 等待tag_enter消失")
            for attempt in range(30):
                # 每5次检查一次任务状态
                if attempt > 0 and attempt % 5 == 0:
                    if not self._check_task_status(task_id):
                        logger.warning("任务已被取消或过期，退出角色选择")
                        return False
                
                img = screenshot()
                if img is None:
                    time.sleep(1)
                    continue
                
                if not tag_enter.appeear_on(img, queue=set()):
                    logger.info("✅ tag_enter已消失，角色选择完成")
                    break
                
                # 如果tag_enter还在，点击继续
                logger.info(f"tag_enter仍存在，点击继续 (尝试{attempt + 1})")
                tap(680, 270)  # 点击屏幕继续
                time.sleep(2)
            
            # 角色选择完成，更新状态为role_selected
            logger.info("📊 更新状态: role_selected")
            self._update_step(task_id, "role_selected", timeout_minutes=5)
            
            # 等待用户确认完成
            return self._wait_for_user_completion(task_id)
            
        except Exception as e:
            logger.error(f"处理角色选择失败: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def _wait_for_user_completion(self, task_id: str) -> bool:
        """等待网页用户点击扫码完成"""
        logger.info("⏳ 等待用户在网页上确认扫码完成...")
        
        try:
            max_wait_time = 300  # 5分钟
            start_time = time.time()
            
            while time.time() - start_time < max_wait_time:
                # 检查任务完成状态
                completion_data = self._check_completion_status(task_id)
                if completion_data and completion_data.get('is_completed'):
                    logger.info("✅ 用户已确认扫码完成")
                    return True
                
                # 检查任务是否还有效
                if not self._check_task_status(task_id):
                    logger.error("❌ 任务状态异常")
                    return False
                
                time.sleep(2)  # 每2秒检查一次
            
            logger.error("❌ 等待用户确认超时")
            return False
            
        except Exception as e:
            logger.error(f"等待用户确认失败: {e}")
            return False
    
    def _handle_role_selection_conditional(self, task_id: str) -> bool:
        """条件性处理角色选择阶段（旧方法，保留兼容性）"""
        logger.info("🎭 开始检测是否需要角色选择")
        
        try:
            # 先处理可能还存在的enter2
            logger.info("检查是否还有enter2需要处理...")
            for attempt in range(10):
                img = screenshot()
                if img is None:
                    time.sleep(1)
                    continue
                
                if enter2.appeear_on(img, queue=set()):
                    logger.info(f"检测到enter2，点击固定坐标 (尝试{attempt + 1})")
                    tap(480, 397)  # 或其他固定坐标
                    time.sleep(2)
                else:
                    logger.info("enter2已消失，开始等待tag_enter")
                    break
            
            # 等待tag_enter出现（设置超时）
            logger.info("⏳ 等待tag_enter出现（10秒超时）...")
            tag_enter_found = False
            start_time = time.time()
            timeout = 10  # 10秒超时
            last_check = 0
            
            while time.time() - start_time < timeout:
                # 每3秒检查一次任务状态
                current_time = time.time()
                if current_time - last_check >= 3:
                    if not self._check_task_status(task_id):
                        logger.warning("任务已被取消或过期，退出角色选择")
                        return False
                    last_check = current_time
                
                img = screenshot()
                if img is None:
                    time.sleep(1)
                    continue
                
                if tag_enter.appeear_on(img, queue=set()):
                    logger.info("✅ 检测到tag_enter，需要角色选择")
                    tag_enter_found = True
                    break
                
                time.sleep(1)
            
            if not tag_enter_found:
                logger.info("✅ 未检测到tag_enter，无需角色选择，直接完成任务")
                return True  # 直接返回成功，进入完成阶段
            
            # 执行角色选择流程
            logger.info("📍 执行角色选择流程")
            
            # 截图并上传
            img = screenshot()
            if img is None:
                logger.error("❌ 截图失败")
                return False
            
            if not self._upload_image(task_id, img, "角色选择界面", "role_selection"):
                logger.error("❌ 上传角色选择截图失败")
                return False
            
            # 获取用户的角色选择
            logger.info("⏳ 等待用户选择角色...")
            role_choice = self._get_user_role_choice(task_id)
            if role_choice is None:
                logger.error("❌ 获取用户角色选择失败")
                return False
            
            logger.info(f"✅ 用户选择了角色: {role_choice}")
            
            # 根据用户选择点击对应坐标
            if role_choice == 1:
                logger.info("点击角色1: (191, 124)")
                tap(191, 124)
            elif role_choice == 2:
                logger.info("点击角色2: (167, 230)")
                tap(167, 230)
            elif role_choice == 3:
                logger.info("点击角色3: (161, 309)")
                tap(161, 309)
            elif role_choice == 4:
                logger.info("点击角色4: (214, 417)")
                tap(214, 417)
            else:
                logger.warning(f"未知的角色选择: {role_choice}，使用默认角色1")
                tap(191, 124)
            
            time.sleep(3)
            
            # 处理tag_enter持续出现
            logger.info("📍 处理tag_enter持续出现")
            return self._handle_tag_enter_completion()
            
        except Exception as e:
            logger.error(f"处理角色选择失败: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def _handle_tag_enter_completion(self) -> bool:
        """处理tag_enter持续出现直到消失"""
        logger.info("🔄 处理tag_enter持续出现")
        
        try:
            max_attempts = 30
            tag_enter_gone = False
            
            for attempt in range(max_attempts):
                # 每5次检查一次任务状态
                if attempt > 0 and attempt % 5 == 0:
                    if not self._check_task_status(task_id):
                        logger.warning("任务已被取消或过期，退出tag_enter处理")
                        return False
                
                img = screenshot()
                if img is None:
                    time.sleep(1)
                    continue
                
                if tag_enter.appeear_on(img, queue=set()):
                    logger.info(f"tag_enter仍然存在，点击区域(560, 0, 800, 540) (尝试{attempt + 1})")
                    # 点击区域的中心点
                    tap(680, 270)  # 区域中心点
                    time.sleep(2)
                else:
                    logger.info("✅ tag_enter已消失")
                    tag_enter_gone = True
                    break
            
            if tag_enter_gone:
                logger.info("⏳ 等待4秒确认完成...")
                time.sleep(4)
                return True
            else:
                logger.warning("⚠️ tag_enter处理超时，但继续完成任务")
                return True
            
        except Exception as e:
            logger.error(f"处理tag_enter完成阶段失败: {e}")
            return False
    
    def _get_user_region_choice(self, task_id: str) -> Optional[int]:
        """获取用户的选区选择"""
        try:
            # 调用新的API获取用户选区选择
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/get_region_choice/"
            
            max_wait_time = 300  # 5分钟
            start_time = time.time()
            
            while time.time() - start_time < max_wait_time:
                response = requests.get(url, timeout=10)
                
                if response.status_code == 200:
                    result = response.json()
                    if result.get('has_choice'):
                        choice = result.get('choice')
                        logger.info(f"获取到用户选区选择: {choice}")
                        return choice
                
                time.sleep(2)
            
            logger.error("获取用户选区选择超时")
            return None
            
        except Exception as e:
            logger.error(f"获取用户选区选择失败: {e}")
            return None
    
    def _get_user_role_choice(self, task_id: str) -> Optional[int]:
        """获取用户的角色选择"""
        try:
            # 调用新的API获取用户角色选择
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/get_role_choice/"
            
            max_wait_time = 300  # 5分钟
            start_time = time.time()
            
            while time.time() - start_time < max_wait_time:
                response = requests.get(url, timeout=10)
                
                if response.status_code == 200:
                    result = response.json()
                    if result.get('has_choice'):
                        choice = result.get('choice')
                        logger.info(f"获取到用户角色选择: {choice}")
                        return choice
                
                time.sleep(2)
            
            logger.error("获取用户角色选择超时")
            return None
            
        except Exception as e:
            logger.error(f"获取用户角色选择失败: {e}")
            return None
    
    
    def _complete_task(self, task_id: str) -> bool:
        """完成任务 - 关闭游戏并抓取数据"""
        logger.info("🎉 开始完成扫码任务流程")
        
        try:
            # 先关闭阴阳师
            logger.info("🎮 关闭阴阳师...")
            close_yys()
            time.sleep(2)  # 等待游戏完全关闭
            
            # 使用原有的数据抓取方法
            logger.info("📊 开始抓取用户数据...")
            pull_success = self._pull_userdata(task_id)
            
            if pull_success:
                logger.info("✅ 用户数据抓取成功")
            else:
                logger.warning("⚠️ 用户数据抓取失败")
            
            # 获取detail_id用于完成通知
            task_info = self._get_task_info(task_id)
            detail_id = self._get_detail_id_from_task(task_info)
            
            # 发送完成通知
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/complete/"
            data = {
                "result": {
                    "success": pull_success,
                    "region": "选定区域",
                    "platform": self._get_selected_platform(task_id),
                    "detail_id": detail_id,
                    "completed_at": datetime.now().isoformat() + "Z"
                }
            }
            
            response = requests.post(url, json=data, timeout=10)
            
            if response.status_code == 200:
                logger.info("✅ 任务完成通知已发送")
                return True
            else:
                logger.error(f"任务完成通知失败: {response.status_code} {response.text}")
                return False
                
        except Exception as e:
            logger.error(f"完成任务失败: {e}")
            return False
    
    def _pull_userdata(self, task_id: str) -> bool:
        """抓取用户数据"""
        try:
            # 获取任务信息中的用户detail_id
            task_info = self._get_task_info(task_id)
            if not task_info:
                logger.error("无法获取任务信息")
                return False
            
            # 从用户信息中获取detail_id（新的数据格式）
            detail_id = self._get_detail_id_from_task(task_info)
            
            if not detail_id:
                logger.error("任务中没有detail_id信息")
                logger.debug(f"任务信息结构: {task_info}")
                return False
            
            logger.info(f"使用detail_id: {detail_id} 拉取用户数据")
            
            # 使用完整的设备ID
            logger.info(f"使用扫码设备: {self.device_id}")
            
            # 抓取信息前先关闭扫码模拟器的阴阳师
            logger.info("📱 抓取信息前关闭扫码模拟器的阴阳师...")
            try:
                # 提取端口号用于close_yys_by_port函数（该函数可能只需要端口号）
                port_only = self._extract_port_from_device_id(self.device_id)
                from module.base.method.adb import close_yys_by_port
                close_yys_by_port(port_only)
                logger.info(f"✅ 已关闭端口 {port_only} 的阴阳师")
            except ImportError:
                # 如果没有按端口关闭的函数，使用通用关闭函数
                logger.info("使用通用方法关闭阴阳师...")
                close_yys()
            except Exception as e:
                logger.warning(f"关闭阴阳师时出错: {e}")
            
            # 调用现有的数据抓取函数，使用完整的设备ID
            logger.info("🔍 开始抓取用户数据...")
            pull_userdata_id_port(detail_id, port=self.device_id)
            
            logger.info("✅ 用户数据拉取完成")
            return True
            
        except Exception as e:
            logger.error(f"抓取用户数据失败: {e}")
            return False
    
    def _upload_image(self, task_id: str, image, description: str, step: str) -> bool:
        """上传图片到服务器"""
        try:
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/image/"
            logger.debug(f"图片上传URL: {url}")
            logger.debug(f"上传参数 - task_id: {task_id}, description: {description}, step: {step}")
            
            # 检查图像是否有效
            if image is None:
                logger.error("上传的图像为空")
                return False
            
            # 将图像编码为PNG格式
            _, encoded_image = cv2.imencode('.png', image)
            if not _:
                logger.error("图像编码为PNG失败")
                return False
                
            image_bytes = io.BytesIO(encoded_image.tobytes())
            logger.debug(f"图像编码成功，大小: {len(encoded_image)} 字节")
            
            files = {"image": ("screenshot.png", image_bytes, "image/png")}
            data = {
                "description": description,
                "step": step
            }
            
            logger.debug("开始上传图片...")
            response = requests.post(url, files=files, data=data, timeout=30)
            logger.debug(f"上传响应状态码: {response.status_code}")
            
            if response.status_code == 200:
                logger.info(f"✅ 图片上传成功: {description}")
                try:
                    response_data = response.json()
                    logger.debug(f"上传响应数据: {response_data}")
                except:
                    pass
                return True
            else:
                logger.error(f"图片上传失败: {response.status_code} {response.text}")
                
                # 再次检查任务是否存在
                logger.debug("检查任务是否还存在...")
                task_info = self._get_task_info(str(task_id))
                if task_info:
                    logger.debug(f"任务仍然存在: {task_info.get('task_id')}, 状态: {task_info.get('status')}")
                else:
                    logger.error(f"任务 {task_id} 确实不存在了")
                
                return False
                
        except Exception as e:
            logger.error(f"上传图片出错: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def _get_task_info(self, task_id: str) -> Optional[Dict]:
        """获取任务信息"""
        try:
            # 使用新的任务状态查询API
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/info/"
            response = requests.get(url, timeout=10)
            
            if response.status_code == 200:
                response_data = response.json()
                logger.debug(f"获取任务信息响应: {response_data}")
                if response_data.get('success'):
                    data = response_data.get('data')
                    logger.debug(f"返回的任务数据: {data}")
                    return data
            elif response.status_code == 404:
                logger.warning(f"任务 {task_id} 不存在")
                return None
            else:
                logger.warning(f"获取任务信息失败: {response.status_code} {response.text}")
            
        except Exception as e:
            logger.debug(f"获取任务信息失败: {e}")
        
        return None
    
    def _check_task_status(self, task_id: str) -> bool:
        """检查任务状态，如果任务死掉或过期则返回False"""
        try:
            # 检查是否超时
            if hasattr(self, '_task_start_times') and task_id in self._task_start_times:
                elapsed = time.time() - self._task_start_times[task_id]
                if elapsed > 3600:  # 1小时总体超时
                    logger.error(f"⏰ 任务 {task_id} 总体执行超时 (1小时)")
                    self._terminate_task(str(task_id), "总体执行超时", force=True)
                    return False
            
            task_info = self._get_task_info(task_id)
            if not task_info:
                logger.error(f"❌ 任务 {task_id} 不存在，退出扫码流程")
                return False
            
            # 检查任务是否过期
            if task_info.get('is_expired', False):
                logger.error(f"❌ 任务 {task_id} 已过期，退出扫码流程")
                return False
            
            # 检查任务是否可能死掉
            if task_info.get('is_potentially_dead', False):
                dead_reason = task_info.get('dead_reason', '未知原因')
                logger.error(f"❌ 任务 {task_id} 可能已死掉: {dead_reason}，退出扫码流程")
                return False
            
            # 检查任务状态
            status = task_info.get('status', '')
            if status in ['failed', 'completed']:
                logger.warning(f"⚠️ 任务 {task_id} 状态为 {status}，退出扫码流程")
                return False
            
            # 检查是否被其他进程取消
            if status == 'cancelled':
                logger.warning(f"⚠️ 任务 {task_id} 已被取消，退出扫码流程")
                return False
            
            # 任务正常
            current_step = task_info.get('current_step', '')
            step_display = task_info.get('step_display', '')
            logger.debug(f"✅ 任务 {task_id} 状态正常: {step_display} ({current_step})")
            return True
            
        except Exception as e:
            logger.error(f"检查任务状态出错: {e}")
            return False
    
    def _get_selected_platform(self, task_id: str) -> str:
        """获取用户选择的平台"""
        task_info = self._get_task_info(task_id)
        if task_info:
            return task_info.get('user_selections', {}).get('platform', 'unknown')
        return 'unknown'
    
    def _get_detail_id_from_task(self, task_info: Dict) -> Optional[str]:
        """从任务信息中提取detail_id"""
        if not task_info:
            return None
        
        try:
            # 新格式：直接从根级别获取detail_id
            detail_id = task_info.get('detail_id')
            logger.debug(f"从task_info获取的detail_id原始值: {detail_id} (类型: {type(detail_id)})")
            
            if detail_id is not None:
                logger.debug(f"解析到detail_id: {detail_id}")
                return str(detail_id)
            
            # 兼容旧格式：user_info.user_data.details.detail_id
            user_info = task_info.get('user_info', {})
            if user_info:
                user_data = user_info.get('user_data', {})
                details = user_data.get('details', {})
                old_detail_id = details.get('detail_id')
                logger.debug(f"从旧格式获取的detail_id: {old_detail_id}")
                if old_detail_id is not None:
                    logger.debug(f"从user_info结构解析detail_id: {old_detail_id}")
                    return str(old_detail_id)
            
            # 都没有找到
            logger.debug(f"未找到detail_id，任务结构: {list(task_info.keys())}")
            return None
            
        except Exception as e:
            logger.error(f"解析detail_id失败: {e}")
            return None
    
    def _send_message_to_user(self, task_id: str, message: str) -> bool:
        """发送消息给用户"""
        try:
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/message/"
            data = {
                "message": message
            }
            
            logger.debug(f"发送用户消息: {message}")
            response = requests.post(url, json=data, timeout=10)
            
            if response.status_code == 200:
                logger.info(f"✅ 消息发送成功: {message}")
                return True
            else:
                logger.error(f"消息发送失败: {response.status_code} {response.text}")
                return False
                
        except Exception as e:
            logger.error(f"发送消息出错: {e}")
            return False
    
    def _get_click_position(self, task_id: str) -> Optional[Dict]:
        """获取用户点击位置"""
        try:
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/click/"
            logger.debug(f"🔍 请求点击位置: {url}")
            response = requests.get(url, timeout=10)
            
            if response.status_code == 200:
                result = response.json()
                logger.debug(f"点击位置API响应: {result}")
                return result
            else:
                logger.debug(f"获取点击位置失败: {response.status_code} - {response.text}")
                return None
                
        except Exception as e:
            logger.debug(f"获取点击位置出错: {e}")
            return None
    
    def _check_completion_status(self, task_id: str) -> Optional[Dict]:
        """检查任务完成状态"""
        try:
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/check_completion/"
            response = requests.get(url, timeout=10)
            
            if response.status_code == 200:
                result = response.json()
                if result.get('success', True):  # 如果没有success字段，默认为成功
                    return result.get('data', result)  # 返回data字段或整个结果
                else:
                    logger.warning(f"检查任务完成状态失败: {result.get('error', '未知错误')}")
                    return None
            else:
                logger.warning(f"检查任务完成状态失败: {response.status_code}")
                return None
                
        except Exception as e:
            logger.error(f"检查任务完成状态出错: {e}")
            return None
    

    def _check_risk_verification(self, image) -> bool:
        """检查是否出现风险验证"""
        try:
            if image is None:
                return False
            
            # 检测风险验证图标
            if hasattr(fengxian, 'appeear_on') and fengxian.appeear_on(image, queue=set()):
                logger.warning("⚠️ 检测到风险验证界面")
                return True
            
            return False
            
        except Exception as e:
            logger.error(f"风险验证检测出错: {e}")
            return False

    def _update_step(self, task_id: str, step: str, timeout_minutes: int = 5) -> bool:
        """更新任务步骤"""
        try:
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/step/"
            data = {
                "step": step,
                "timeout_minutes": timeout_minutes
            }
            
            logger.debug(f"更新任务步骤: {step}")
            response = requests.post(url, json=data, timeout=10)
            
            if response.status_code == 200:
                logger.info(f"✅ 任务步骤更新成功: {step}")
                return True
            else:
                logger.error(f"任务步骤更新失败: {response.status_code} {response.text}")
                return False
                
        except Exception as e:
            logger.error(f"更新任务步骤出错: {e}")
            return False

    def _terminate_task(self, task_id: str, reason: str, force: bool = False) -> bool:
        """终止任务"""
        try:
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/terminate/"
            data = {
                "reason": reason,
                "force": force
            }
            
            logger.warning(f"终止任务: {reason}")
            response = requests.post(url, json=data, timeout=10)
            
            if response.status_code == 200:
                logger.info(f"✅ 任务终止成功: {reason}")
                return True
            else:
                logger.error(f"任务终止失败: {response.status_code} {response.text}")
                return False
                
        except Exception as e:
            logger.error(f"终止任务出错: {e}")
            return False

    def _get_task_info(self, task_id: str) -> Optional[Dict]:
        """获取任务详细信息"""
        try:
            url = f"{self.base_url}/api/external/{self.admin_code}/scan/{task_id}/info/"
            response = requests.get(url, timeout=10)
            
            if response.status_code == 200:
                result = response.json()
                if result.get('success', True):  # 如果没有success字段，默认为成功
                    return result.get('data', result)  # 返回data字段或整个结果
                else:
                    logger.warning(f"获取任务信息失败: {result.get('error', '未知错误')}")
                    return None
            else:
                logger.debug(f"获取任务信息失败: {response.status_code}")
                return None
                
        except Exception as e:
            logger.error(f"获取任务信息出错: {e}")
            return None

# 便捷函数
def start_external_scan_handler(admin_code: str = "a1e6b41730c14a34", device_id: str = None, group_key: str = None):
    """启动外部扫码任务处理器
    
    Args:
        admin_code: 管理员代码
        device_id: 设备ID
        group_key: 分组标识，用于任务分流
    """
    handler = ExternalScanHandler(admin_code, device_id=device_id, group_key=group_key)
    handler.run_scan_loop()


if __name__ == "__main__":
    # 测试代码
    handler = ExternalScanHandler()
    print("🚀 外部扫码任务处理器已创建")
    
    # 测试获取任务
    task = handler._get_next_scan_task()
    if task:
        print(f"📋 获取到测试任务: {task.get('id')}")
    else:
        print("⏳ 当前无待处理任务")