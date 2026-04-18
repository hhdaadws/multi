"""
扫码登录状态机的具体状态实现
"""

import time
import requests
import cv2
from typing import Optional
from module.base.logger_manager import logger
from module.base.method.adb import screenshot, tap, screenshot_area
from module.base.utils import generate_normal_point
from module.jiyang.saoma_state_machine import (
    SaomaStateBase, SaomaState, SaomaContext,
    is_game_started, is_qr_code_detected, is_system_selected, 
    is_server_selected, has_admin_choice, is_retry_exceeded
)
from module.jiyang.jiyang import (
    close_yys, start_yys, start_yys1, start_yys_jian_rong,
    save_screenshot, delete_folder_if_exists, adb_delete_folder,
    upload_img_saoma, pull_userdata_id, queue
)

# 导入模板对象（需要根据实际情况调整）
try:
    from module.jiyang.asserts import ying, wy, cha3, accept1, accept, ac, anzhuo, ios, enter1, enter, jiancheng
except ImportError:
    logger.warning("部分模板对象导入失败，请检查asserts.py")


class InitState(SaomaStateBase):
    """初始化状态"""
    
    def __init__(self):
        super().__init__(SaomaState.INIT)
        self.add_transition(lambda ctx: True, SaomaState.STARTING_GAME)
    
    def enter(self, context: SaomaContext):
        logger.info("开始扫码登录流程初始化")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        try:
            # 清理旧数据
            delete_folder_if_exists('c:/data/logindata', context.task.id)
            adb_delete_folder()
            
            logger.info("初始化完成，准备启动游戏")
            return SaomaState.STARTING_GAME
            
        except Exception as e:
            logger.error(f"初始化失败: {e}")
            context.error_message = f"初始化失败: {e}"
            return SaomaState.ERROR
    
    def exit(self, context: SaomaContext):
        pass


class StartingGameState(SaomaStateBase):
    """启动游戏状态"""
    
    def __init__(self):
        super().__init__(SaomaState.STARTING_GAME)
        self.add_transition(is_game_started, SaomaState.FINDING_LOGIN_ENTRY)
        self.add_transition(is_retry_exceeded, SaomaState.ERROR)
    
    def enter(self, context: SaomaContext):
        logger.info("启动阴阳师游戏")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        try:
            # 根据配置选择启动方式
            from module.base.utils import load_variables_from_txt
            config = load_variables_from_txt()
            jianrongstart = config.get('jianrongstart', '否')
            startyys_type = config.get('startyys_type', '0')
            
            if jianrongstart == "是":
                start_yys_jian_rong()
            else:
                if startyys_type == '1':
                    logger.info("启动方式为不确认启动")
                    start_yys1()
                else:
                    logger.info("启动方式为确认启动") 
                    start_yys()
            
            # 等待游戏启动
            time.sleep(2)  # 减少启动等待时间
            return SaomaState.FINDING_LOGIN_ENTRY
            
        except Exception as e:
            logger.error(f"启动游戏失败: {e}")
            context.retry_count += 1
            if context.retry_count >= context.max_retries:
                context.error_message = f"启动游戏失败: {e}"
                return SaomaState.ERROR
            return None  # 重试
    
    def exit(self, context: SaomaContext):
        pass


class FindingLoginEntryState(SaomaStateBase):
    """寻找登录入口状态"""
    
    def __init__(self):
        super().__init__(SaomaState.FINDING_LOGIN_ENTRY)
        self.add_transition(lambda ctx: ctx.qr_code_detected, SaomaState.DETECTING_QR_CODE)
        self.add_transition(is_retry_exceeded, SaomaState.ERROR)
    
    def enter(self, context: SaomaContext):
        logger.info("寻找登录入口")
        context.retry_count = 0
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        max_attempts = 20  # 最多尝试20次
        
        for attempt in range(max_attempts):
            try:
                # 检查是否被阻塞
                from module.jiyang.jiyang import blocked
                if blocked:
                    img = screenshot()
                    close_yys()
                    save_screenshot(img, context.task)
                    adb_delete_folder()
                    context.error_message = "账号被封或其他异常"
                    return SaomaState.ERROR
                
                logger.info(f"启动循环 (尝试 {attempt + 1}/{max_attempts})")
                image = screenshot()
                
                # 寻找樱之华图标
                logger.info("寻找樱之华图标")
                if hasattr(ying, 'appeear_on') and ying.appeear_on(image, queue):
                    points = generate_normal_point(50, 270, 60, 500)
                    tap(points[0], points[1])
                    logger.info("找到樱之华图标")
                    time.sleep(1)
                    continue
                
                # 寻找网易图标
                logger.info("寻找网易图标")
                if hasattr(wy, 'appeear_on') and wy.appeear_on(image, queue):
                    points = generate_normal_point(571, 263, 580, 270)
                    tap(points[0], points[1])
                    logger.info("找到网易图标，点击扫码")
                    time.sleep(1)  # 减少点击后等待时间
                    return SaomaState.DETECTING_QR_CODE
                
                # 处理其他可能的弹窗
                if hasattr(cha3, 'appeear_on_then_click') and cha3.appeear_on_then_click(image, queue):
                    continue
                
                if hasattr(accept1, 'appeear_on_then_click') and accept1.appeear_on_then_click(image, queue):
                    continue
                
                if hasattr(accept, 'appeear_on_then_click') and accept.appeear_on_then_click(image, queue):
                    continue
                
                # 随机点击屏幕
                points = generate_normal_point(100, 100, 860, 300)
                tap(points[0], points[1])
                time.sleep(1)  # 减少默认点击等待时间
                
            except Exception as e:
                logger.error(f"寻找登录入口出错: {e}")
                time.sleep(1)
        
        # 超过最大尝试次数
        context.retry_count += 1
        if context.retry_count >= context.max_retries:
            context.error_message = "无法找到登录入口"
            return SaomaState.ERROR
        
        return None  # 继续重试
    
    def exit(self, context: SaomaContext):
        pass


class DetectingQRCodeState(SaomaStateBase):
    """检测二维码状态"""
    
    def __init__(self):
        super().__init__(SaomaState.DETECTING_QR_CODE)
        self.add_transition(is_qr_code_detected, SaomaState.UPLOADING_QR_CODE)
        self.add_transition(is_retry_exceeded, SaomaState.ERROR)
    
    def enter(self, context: SaomaContext):
        logger.info("进入二维码检测循环")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        max_attempts = 30  # 最多检测30次
        
        for attempt in range(max_attempts):
            try:
                logger.info(f"检测二维码 (尝试 {attempt + 1}/{max_attempts})")
                img = screenshot()
                
                if img is None:
                    time.sleep(1)
                    continue
                
                # 处理可能的弹窗
                if hasattr(ac, 'appeear_on_then_click') and ac.appeear_on_then_click(img, queue):
                    continue
                
                # 检测二维码
                if self._detect_qr_code(img):
                    logger.info("✅ 检测到二维码!")
                    context.qr_code_detected = True
                    context.qr_code_image = img
                    return SaomaState.UPLOADING_QR_CODE
                
                time.sleep(1)
                
            except Exception as e:
                logger.error(f"二维码检测出错: {e}")
                time.sleep(1)
        
        # 检测失败
        context.retry_count += 1
        if context.retry_count >= context.max_retries:
            context.error_message = "无法检测到二维码"
            return SaomaState.ERROR
        
        return None
    
    def _detect_qr_code(self, image) -> bool:
        """
        检测图像中是否包含二维码
        这里使用简单的黑白像素比例检测，可以替换为更精确的方法
        """
        try:
            # 转换为灰度图
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            
            # 应用阈值
            _, binary = cv2.threshold(gray, 127, 255, cv2.THRESH_BINARY)
            
            # 计算黑白像素比例
            total_pixels = binary.shape[0] * binary.shape[1]
            white_pixels = cv2.countNonZero(binary)
            black_pixels = total_pixels - white_pixels
            
            # 如果黑白像素比例接近且有一定的图案复杂度，可能是二维码
            ratio = min(white_pixels, black_pixels) / max(white_pixels, black_pixels)
            
            # 简单的二维码检测逻辑（可以改进）
            if 0.3 < ratio < 0.7:  # 黑白比例相对平衡
                logger.debug(f"检测到可能的二维码模式，黑白比例: {ratio:.2f}")
                return True
            
            return False
            
        except Exception as e:
            logger.error(f"二维码检测算法出错: {e}")
            return False
    
    def exit(self, context: SaomaContext):
        pass


class UploadingQRCodeState(SaomaStateBase):
    """上传二维码状态"""
    
    def __init__(self):
        super().__init__(SaomaState.UPLOADING_QR_CODE)
        self.add_transition(lambda ctx: True, SaomaState.SELECTING_SYSTEM)
    
    def enter(self, context: SaomaContext):
        logger.info("上传二维码给管理员")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        try:
            if context.qr_code_image is not None:
                upload_img_saoma(context.task, context.qr_code_image)
                logger.info("二维码上传成功")
                time.sleep(1)  # 减少上传后等待时间
                return SaomaState.SELECTING_SYSTEM
            else:
                context.error_message = "没有二维码图像可上传"
                return SaomaState.ERROR
                
        except Exception as e:
            logger.error(f"上传二维码失败: {e}")
            context.error_message = f"上传二维码失败: {e}"
            return SaomaState.ERROR
    
    def exit(self, context: SaomaContext):
        pass


class SelectingSystemState(SaomaStateBase):
    """选择系统状态"""
    
    def __init__(self):
        super().__init__(SaomaState.SELECTING_SYSTEM)
        self.add_transition(is_system_selected, SaomaState.SELECTING_SERVER)
        self.add_transition(is_retry_exceeded, SaomaState.ERROR)
    
    def enter(self, context: SaomaContext):
        logger.info("进入系统选择循环")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        max_attempts = 20
        
        for attempt in range(max_attempts):
            try:
                logger.info(f"选择系统 (尝试 {attempt + 1}/{max_attempts})")
                img = screenshot()
                time.sleep(1)
                
                if img is None:
                    continue
                
                # 根据任务配置选择系统
                if context.task.system == "安卓":
                    if hasattr(anzhuo, 'appeear_on_then_click') and anzhuo.appeear_on_then_click(img, queue):
                        logger.info("选择了安卓系统")
                        time.sleep(1)  # 减少系统选择等待时间
                        continue
                else:
                    if hasattr(ios, 'appeear_on_then_click') and ios.appeear_on_then_click(img, queue):
                        logger.info("选择了iOS系统")
                        time.sleep(3)
                        continue
                
                # 检查是否进入下一步
                if hasattr(enter1, 'appeear_on') and enter1.appeear_on(img, queue):
                    logger.info("系统选择完成，进入服务器选择")
                    context.system_selected = True
                    return SaomaState.SELECTING_SERVER
                
                time.sleep(1)
                
            except Exception as e:
                logger.error(f"选择系统出错: {e}")
                time.sleep(1)
        
        # 选择失败
        context.retry_count += 1
        if context.retry_count >= context.max_retries:
            context.error_message = "系统选择失败"
            return SaomaState.ERROR
        
        return None
    
    def exit(self, context: SaomaContext):
        pass


class SelectingServerState(SaomaStateBase):
    """选择服务器状态"""
    
    def __init__(self):
        super().__init__(SaomaState.SELECTING_SERVER)
        self.add_transition(is_server_selected, SaomaState.WAITING_ADMIN_CHOICE)
        self.add_transition(is_retry_exceeded, SaomaState.ERROR)
    
    def enter(self, context: SaomaContext):
        logger.info("进入服务器选择循环")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        max_attempts = 20
        
        for attempt in range(max_attempts):
            try:
                logger.info(f"选择服务器 (尝试 {attempt + 1}/{max_attempts})")
                image = screenshot()
                
                if image is None:
                    time.sleep(1)
                    continue
                
                # 检查是否有服务器选择界面
                if hasattr(enter, 'appeear_on') and enter.appeear_on(image, queue):
                    logger.info("检测到服务器选择界面")
                    
                    # 点击服务器选择按钮（不再依赖OCR识别服务器名称）
                    points = generate_normal_point(376, 379, 576, 404)
                    tap(points[0], points[1])
                    time.sleep(1)
                    
                    points = generate_normal_point(213, 429, 338, 449)
                    tap(points[0], points[1])
                    time.sleep(1)
                    
                    # 截图并上传给管理员确认
                    img = screenshot()
                    time.sleep(2)
                    upload_img_saoma(context.task, img)
                    
                    context.server_selected = True
                    return SaomaState.WAITING_ADMIN_CHOICE
                
                time.sleep(1)
                
            except Exception as e:
                logger.error(f"选择服务器出错: {e}")
                time.sleep(1)
        
        # 选择失败
        context.retry_count += 1
        if context.retry_count >= context.max_retries:
            context.error_message = "服务器选择失败"
            return SaomaState.ERROR
        
        return None
    
    def exit(self, context: SaomaContext):
        pass


class WaitingAdminChoiceState(SaomaStateBase):
    """等待管理员选择状态"""
    
    def __init__(self):
        super().__init__(SaomaState.WAITING_ADMIN_CHOICE)
        self.add_transition(has_admin_choice, SaomaState.CONFIRMING_LOGIN)
        self.add_transition(lambda ctx: ctx.is_timeout(), SaomaState.TIMEOUT)
    
    def enter(self, context: SaomaContext):
        logger.info("等待管理员选择")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        fetch_url = f"http://{context.base_url}/accounts/api/fetch_message/"
        max_wait_time = 60  # 最多等待60秒
        start_wait = time.time()
        
        while time.time() - start_wait < max_wait_time:
            try:
                response = requests.get(fetch_url, timeout=10)
                if response.status_code == 200:
                    data = response.json()
                    if data.get("message"):
                        logger.info(f"✅ 收到管理员消息: {data['message']}")
                        choice = int(data["message"])
                        context.admin_choice = choice
                        return SaomaState.CONFIRMING_LOGIN
                    else:
                        logger.debug("⏳ 无新消息，继续轮询...")
                else:
                    logger.warning(f"❌ 服务器错误: {response.status_code} {response.text}")
                
                time.sleep(5)  # 每5秒轮询一次
                
            except requests.RequestException as e:
                logger.error(f"❌ 网络错误: {e}")
                time.sleep(5)
            except ValueError as e:
                logger.error(f"❌ 消息格式错误: {e}")
                time.sleep(5)
        
        # 等待超时
        context.error_message = "等待管理员选择超时"
        return SaomaState.TIMEOUT
    
    def exit(self, context: SaomaContext):
        pass


class ConfirmingLoginState(SaomaStateBase):
    """确认登录状态"""
    
    def __init__(self):
        super().__init__(SaomaState.CONFIRMING_LOGIN)
        self.add_transition(lambda ctx: True, SaomaState.LOGIN_SUCCESS)
    
    def enter(self, context: SaomaContext):
        logger.info("执行管理员选择的登录操作")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        try:
            if context.admin_choice == 1:
                tap(212, 420)
                logger.info("执行选择1")
            elif context.admin_choice == 2:
                tap(394, 401)
                logger.info("执行选择2")
            else:
                logger.warning(f"未知的管理员选择: {context.admin_choice}")
            
            time.sleep(2)
            
            # 检查登录是否成功
            return self._check_login_success(context)
            
        except Exception as e:
            logger.error(f"确认登录失败: {e}")
            context.error_message = f"确认登录失败: {e}"
            return SaomaState.ERROR
    
    def _check_login_success(self, context: SaomaContext) -> SaomaState:
        """检查登录是否成功"""
        max_check_time = 30  # 最多检查30秒
        start_check = time.time()
        
        while time.time() - start_check < max_check_time:
            try:
                image = screenshot()
                if image is None:
                    time.sleep(1)
                    continue
                
                # 检查进入按钮
                if hasattr(enter1, 'appeear_on') and enter1.appeear_on(image, queue):
                    points = generate_normal_point(540, 440, 533, 461)
                    tap(points[0], points[1])
                    time.sleep(3)
                    continue
                
                # 检查是否成功进入游戏
                if hasattr(jiancheng, 'appeear_on') and jiancheng.appeear_on(image, queue):
                    logger.info("✅ 登录成功！")
                    
                    # 拉取用户数据
                    pull_userdata_id(context.task.id)
                    pull_userdata_id(context.task.id)
                    
                    # 关闭游戏
                    close_yys()
                    
                    logger.info("扫码登录流程完成")
                    return SaomaState.LOGIN_SUCCESS
                
                # 继续等待
                points = generate_normal_point(700, 170, 900, 200)
                tap(points[0], points[1])
                time.sleep(5)
                
            except Exception as e:
                logger.error(f"检查登录状态出错: {e}")
                time.sleep(1)
        
        # 登录检查超时
        context.error_message = "登录确认超时"
        return SaomaState.LOGIN_FAILED
    
    def exit(self, context: SaomaContext):
        pass


class LoginSuccessState(SaomaStateBase):
    """登录成功状态"""
    
    def __init__(self):
        super().__init__(SaomaState.LOGIN_SUCCESS)
    
    def enter(self, context: SaomaContext):
        logger.info("🎉 扫码登录成功!")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        return None  # 终止状态
    
    def exit(self, context: SaomaContext):
        pass


class LoginFailedState(SaomaStateBase):
    """登录失败状态"""
    
    def __init__(self):
        super().__init__(SaomaState.LOGIN_FAILED)
    
    def enter(self, context: SaomaContext):
        logger.error(f"❌ 扫码登录失败: {context.error_message}")
        # 关闭游戏
        try:
            close_yys()
            logger.info("已关闭阴阳师游戏")
        except Exception as e:
            logger.error(f"关闭游戏失败: {e}")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        return None  # 终止状态
    
    def exit(self, context: SaomaContext):
        pass


class ErrorState(SaomaStateBase):
    """错误状态"""
    
    def __init__(self):
        super().__init__(SaomaState.ERROR)
    
    def enter(self, context: SaomaContext):
        logger.error(f"💥 扫码流程出现错误: {context.error_message}")
        # 关闭游戏
        try:
            close_yys()
            logger.info("已关闭阴阳师游戏")
        except Exception as e:
            logger.error(f"关闭游戏失败: {e}")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        return None  # 终止状态
    
    def exit(self, context: SaomaContext):
        pass


class TimeoutState(SaomaStateBase):
    """超时状态"""
    
    def __init__(self):
        super().__init__(SaomaState.TIMEOUT)
    
    def enter(self, context: SaomaContext):
        logger.error("⏰ 扫码登录超时")
        # 关闭游戏
        try:
            close_yys()
            logger.info("已关闭阴阳师游戏")
        except Exception as e:
            logger.error(f"关闭游戏失败: {e}")
    
    def execute(self, context: SaomaContext) -> Optional[SaomaState]:
        return None  # 终止状态
    
    def exit(self, context: SaomaContext):
        pass