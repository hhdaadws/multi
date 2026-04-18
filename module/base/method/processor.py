import re
from datetime import datetime, timedelta
import cv2
from time import sleep

from module.base.logger_manager import logger
from module.base.method.adb import screenshot_area
# ji 类已与 task 类合并，不再需要单独导入 ji
from module.jiyang.jiyang_config import get_run_function
# 延迟导入OCR模块以避免多进程启动时的导入问题
# from module.ocr.ocr import ocrtime, normalize_time, add_delay
from module.base.email_notifier import send_jiyang_notification
from module.base.utils import load_variables_from_txt

# 获取run函数（可能是状态机版本或传统版本）
run = get_run_function()

# 判断是否为时间格式
def is_time_format(time_str):
    pattern = r'^([01]\d|2[0-3]):([0-5]\d):([0-5]\d)$'
    return bool(re.match(pattern, time_str))

# 将 task 的年月日时分转换为 datetime 对象
def get_task_datetime(task):
    return datetime(task.year, task.month, task.day, task.hour, task.minute)

# 将 datetime 更新回 task
def set_task_datetime(task, new_time):
    task.year = new_time.year
    task.month = new_time.month
    task.day = new_time.day
    task.hour = new_time.hour
    task.minute = new_time.minute
    # 关键修复：同时更新target_time属性
    task.target_time = new_time
def execute_saoma(task):
    """
    执行扫码任务（状态机版本）
    """
    from module.jiyang.saoma_state_factory import run_saoma_with_state_machine
    
    logger.info(f"开始执行扫码任务: 用户ID={task.id}, 系统={task.system}")
    
    try:
        # 使用状态机执行扫码登录
        result = run_saoma_with_state_machine(task)
        
        logger.info(f"扫码任务执行完成: 用户ID={task.id}, 结果={result}")
        return result
        
    except Exception as e:
        logger.error(f"扫码任务执行失败: {e}")
        import traceback
        traceback.print_exc()
        return 3000


def execute(task, skip_json_write=False, force_task_type=None):
    """
    执行任务：根据任务时间决定执行寄养还是放卡任务
    优先级：同时到达时优先执行寄养任务
    
    Args:
        task: 任务对象
        skip_json_write: 是否跳过JSON文件写入（云端模式使用）
        force_task_type: 强制执行的任务类型（"foster"/"card"，云端模式使用）
    """
    print(f"DEBUG: processor.py execute() 开始执行任务 ID={task.id}", flush=True)
    img = None
    
    # 云端模式：强制执行指定任务类型，跳过时间判断
    if force_task_type is not None:
        logger.info(f"🌐 云端模式强制执行任务类型: {force_task_type}, ID={task.id}")
        
        if force_task_type == "foster":
            should_execute_jiyang = True
            should_execute_fangka = False
        elif force_task_type == "card":
            should_execute_jiyang = False 
            should_execute_fangka = True
        else:
            logger.error(f"不支持的强制任务类型: {force_task_type}")
            return 999
    else:
        # 本地模式：检查时间并决定任务类型
        should_execute_fangka = False
        should_execute_jiyang = False
        
        # 检查寄养时间
        if task.is_time_exceeded():
            should_execute_jiyang = True
            logger.info(f"寄养时间已到: ID={task.id}")
        
        # 检查放卡时间和类型限制
        fangka_type = getattr(task, 'fangka_type', '无')
        if (hasattr(task, 'is_card_time_exceeded') and task.is_card_time_exceeded() and 
            fangka_type in ['太鼓', '斗鱼']):
            should_execute_fangka = True
            logger.info(f"放卡时间已到且类型有效: ID={task.id}, 类型={fangka_type}")
        elif hasattr(task, 'is_card_time_exceeded') and task.is_card_time_exceeded() and fangka_type == '无':
            logger.debug(f"放卡时间已到但类型为'无'，跳过放卡任务: ID={task.id}")
        
        # 决定执行哪个任务（同时到达优先寄养）
        if should_execute_jiyang and should_execute_fangka:
            logger.info(f"寄养和放卡时间同时到达，优先执行寄养任务: ID={task.id}")
            should_execute_fangka = False
        elif not should_execute_jiyang and not should_execute_fangka:
            logger.info(f"任务时间未到: ID={task.id}, 寄养时间={task.target_time}, 放卡时间={getattr(task, 'card_time', 'N/A')}")
            return 999  # 时间未到的返回码

    # 执行对应的任务
    if should_execute_jiyang:
        print(f"DEBUG: processor.py 准备执行寄养任务 ID={task.id}", flush=True)
        # 执行寄养任务 - 直接使用 task 对象（ji 已与 task 合并）
        # task 对象已经包含所有必需的属性，无需创建新对象
        # 设置设备上下文
        device = getattr(task, 'device', None)
        if device:
            from module.base.method.adb import set_current_adb_device
            set_current_adb_device(device)
            logger.info(f"[processor] 设置设备上下文: {device}")
        logger.info(f"开始执行寄养任务: ID={task.id}, 模式={task.mode}, 服务器={task.server}, friend_request={getattr(task, 'friend_request', '否')}, lunchbox={getattr(task, 'lunchbox', '否')}, fostered_count={getattr(task, 'fostered_count', 0)}/{getattr(task, 'foster_count', 3)}")
        print(f"DEBUG: processor.py 准备调用run()函数 ID={task.id}", flush=True)

        tup = run(task)
        print(f"DEBUG: processor.py run()函数调用完成 ID={task.id}", flush=True)
        result = tup[0] if isinstance(tup, tuple) else tup
        img = tup[1] if isinstance(tup, tuple) else None

        logger.info(f"寄养任务执行完成: ID={task.id}, 结果={result}")
        
    elif should_execute_fangka:
        print(f"DEBUG: processor.py 准备执行放卡任务 ID={task.id}", flush=True)
        # 执行放卡任务 - 直接使用 task 对象（ji 已与 task 合并）
        from module.jiyang.jiyang import run_fangka_task

        # 设置设备上下文 - 与寄养任务保持一致
        device = getattr(task, 'device', None)
        if device:
            from module.base.method.adb import set_current_adb_device
            set_current_adb_device(device)
            logger.info(f"[processor] 设置放卡任务设备上下文: {device}")

        # task 对象已经包含所有放卡属性，保存原始 mode 并临时设置为 "放卡"
        original_mode = task.mode
        task.mode = "放卡"

        print(f"DEBUG: processor.py 放卡配置 - 类型:{getattr(task, 'fangka_type', '无')}, 顺序:{getattr(task, 'fangka_order', '从低到高')}, 范围:{getattr(task, 'fangka_min', 1)}-{getattr(task, 'fangka_max', 6)}", flush=True)

        logger.info(f"开始执行放卡任务: ID={task.id}, 类型={getattr(task, 'fangka_type', '无')}, 范围={getattr(task, 'fangka_min', 1)}-{getattr(task, 'fangka_max', 6)}")
        print(f"DEBUG: processor.py 准备调用run_fangka_task() ID={task.id}", flush=True)

        result = run_fangka_task(task)

        # 恢复原始 mode
        task.mode = original_mode
        print(f"DEBUG: processor.py run_fangka_task()调用完成 ID={task.id}", flush=True)
        
        # 如果放卡任务成功，需要更新原始task对象的放卡时间
        if result == 0:
            # 获取激活小时数并更新下次放卡时间
            try:
                from module.jiyang.jiyang import last_fangka_activated_hours
                if last_fangka_activated_hours:
                    next_card_time = datetime.now() + timedelta(hours=last_fangka_activated_hours)
                    
                    # 更新task对象的放卡时间
                    task.card_time = next_card_time
                    task.card_year = next_card_time.year
                    task.card_month = next_card_time.month
                    task.card_day = next_card_time.day
                    task.card_hour = next_card_time.hour
                    task.card_minute = next_card_time.minute
                    
                    logger.info(f"✅ 放卡任务成功，激活{last_fangka_activated_hours}小时，下次放卡时间：{next_card_time.strftime('%Y-%m-%d %H:%M')}")
                else:
                    logger.warning("放卡任务成功，但未获取到激活时间")
            except Exception as e:
                logger.error(f"更新放卡时间失败: {e}")
            
            logger.info(f"放卡任务成功完成: ID={task.id}")
        else:
            logger.warning(f"放卡任务失败: ID={task.id}, 结果={result}")
        
        logger.info(f"放卡任务执行完成: ID={task.id}, 结果={result}")

    # ========== 云端模式：跳过时间计算，直接返回结果码 ==========
    # 时间计算统一由 DeviceTaskExecutor._update_task_time_to_server() 处理
    if skip_json_write:
        logger.info(f"☁️ 云端模式: 返回结果码 {result}，跳过本地时间计算")
        print(f"DEBUG: processor.py 云端模式直接返回 ID={task.id}, 结果={result}", flush=True)

        # 对于已寄养状态(20)，需要返回图片供OCR处理
        if result == 20 and img is not None:
            return (result, img)
        return result
    # ============================================================

    # 确保记录到账号日志（作为备份，以防 run 函数内部没有记录）
    try:
        from module.base.account_logger import get_account_logger
        account_logger = get_account_logger(task.id)
        
        # 如果没有找到对应的寄养结果日志，补充记录
        recent_logs = account_logger.get_recent_logs(1)
        need_log = True
        
        if recent_logs and 'result_code' in recent_logs[-1]:
            # 检查最近的日志时间是否在5分钟内
            last_log_time = datetime.strptime(recent_logs[-1]['timestamp'], "%Y-%m-%d %H:%M:%S")
            if (datetime.now() - last_log_time).total_seconds() < 300:  # 5分钟内
                need_log = False
                
        if need_log:
            # 补充记录结果
            account_logger.log_jiyang_result(result, {
                "mode": task.mode,
                "server": task.server,
                "source": "processor_backup"
            })
            logger.info(f"已补充记录账号 {task.id} 的寄养结果")
    except Exception as e:
        logger.error(f"记录账号日志失败: {e}")
    
    # 发送邮件通知
    try:
        # 加载配置
        config = load_variables_from_txt()
        email_notification = config.get('email_notification', 'False')
        
        if email_notification == 'True':
            notification_email = config.get('notification_email', '').strip()
            if notification_email:
                notify_config = {
                    'notify_success': config.get('notify_success', 'True') == 'True',
                    'notify_failure': config.get('notify_failure', 'True') == 'True'
                }
                send_jiyang_notification(notification_email, runing, result, notify_config)
                logger.info(f"已发送邮件通知到: {notification_email}")
    except Exception as e:
        logger.error(f"发送邮件通知失败: {e}")

    # 获取当前任务的时间
    task_time = get_task_datetime(task)
    
    # 从配置中获取延时设置
    try:
        config = load_variables_from_txt()
        delay_success = int(config.get('delay_success', '362'))  # 默认6小时2分钟
        delay_no_target = int(config.get('delay_no_target', '60'))  # 默认1小时
        delay_kicked = int(config.get('delay_kicked', '60'))  # 默认1小时
        delay_time_limit = int(config.get('delay_time_limit', '30'))  # 默认30分钟
        delay_invalid = int(config.get('delay_invalid', '10080'))  # 默认7天
        delay_error = int(config.get('delay_error', '80'))  # 默认80分钟
        delay_tuiliao = int(config.get('delay_tuiliao', '120'))  # 默认2小时
    except:
        # 如果读取配置失败，使用默认值
        delay_success = 362
        delay_no_target = 60
        delay_kicked = 60
        delay_time_limit = 30
        delay_invalid = 10080
        delay_error = 80
        delay_tuiliao = 120

    if result == 0:
        new_time = datetime.now() + timedelta(minutes=delay_success)
        logger.info(f"{task} 已完成寄养, 下次执行时间: {new_time} ({delay_success}分钟后)")
    elif result == 1:
        new_time = datetime.now() + timedelta(minutes=delay_no_target)
        logger.info(f"{task} 没找到坑位, {delay_no_target}分钟后再次尝试")
    elif result == 2:
        new_time = datetime.now() + timedelta(minutes=delay_kicked)
        logger.info(f"{task} 被挤号, {delay_kicked}分钟后再次尝试")
    elif result == 20:
        if img is not None:
            try:
                from module.ocr.ocr import v4timeocr, normalize_time, add_delay
                # 使用v4timeocr进行OCR识别
                time_str = v4timeocr(img)
                logger.info(f"已寄养状态 - v4 OCR识别剩余时间: {time_str}")
                
                if time_str and time_str != "0":
                    if is_time_format(time_str):
                        logger.info("符合日期格式，计算下次执行时间")
                        new_time = add_delay(time_str)
                        logger.info(f"下次执行时间: {new_time}")
                    else:
                        logger.info(f"不符合日期格式，{delay_time_limit}分钟后再次尝试")
                        new_time = datetime.now() + timedelta(minutes=delay_time_limit)
                else:
                    new_time = datetime.now() + timedelta(minutes=delay_time_limit)
                    logger.info(f"没识别到时间，{delay_time_limit}分钟后再次尝试")
            except ImportError as e:
                logger.warning(f"OCR模块导入失败: {e}，使用默认延时")
                new_time = datetime.now() + timedelta(minutes=delay_time_limit)
            except Exception as e:
                logger.error(f"OCR识别过程出错: {e}，使用默认延时")
                new_time = datetime.now() + timedelta(minutes=delay_time_limit)
            finally:
                # 已寄养状态需要清理游戏和数据
                try:
                    from module.base.method.adb import close_yys
                    from module.base.method.device_aware_utils import adb_delete_folder_device
                    # 已寄养不需要保存失败截图（因为不是失败）
                    logger.info("已寄养状态OCR完成，关闭游戏并清理数据")
                    # 已寄养是正常状态，不保存到fail文件夹
                    close_yys()
                    sleep(1)
                    adb_delete_folder_device()
                except Exception as cleanup_error:
                    logger.warning(f"清理游戏数据失败: {cleanup_error}")
        else:
            new_time = datetime.now() + timedelta(minutes=delay_time_limit)
            logger.warning(f"已寄养但未获取到截图，{delay_time_limit}分钟后再次尝试")
            # 没有截图也要清理
            try:
                from module.base.method.adb import close_yys
                from module.base.method.device_aware_utils import adb_delete_folder_device
                # 已寄养不需要保存失败截图（因为不是失败）
                logger.info("关闭游戏并清理数据")
                # 已寄养是正常状态，不保存到fail文件夹
                close_yys()
                sleep(1)
                adb_delete_folder_device()
            except Exception as cleanup_error:
                logger.warning(f"清理游戏数据失败: {cleanup_error}")
    elif result == 2000:
        new_time = datetime.now() + timedelta(minutes=delay_invalid)
        task.name = "失效信息"
        logger.info(f"{task} 信息失效")
    elif result == 3000:
        new_time = datetime.now() + timedelta(minutes=delay_error)
        logger.info(f"{task} 卡住了, {delay_error}分钟后再次尝试")
    elif result == 4:
        # 云端模式下退寮延迟从 ErrorCodeManager 获取，本地模式使用配置的延迟
        if skip_json_write:  # 云端模式
            from module.base.error_codes import get_error_code_manager
            tuiliao_delay = get_error_code_manager().get_delay_minutes(4, is_cloud_mode=True)
            logger.info(f"☁️ 云端模式：{task} 检测到退寮, {tuiliao_delay}分钟后再次尝试")
        else:
            tuiliao_delay = delay_tuiliao
            logger.info(f"{task} 检测到退寮, {delay_tuiliao}分钟后再次尝试")
        new_time = datetime.now() + timedelta(minutes=tuiliao_delay)
    elif result == 6000:
        # 检测到藏宝阁，延迟从 ErrorCodeManager 获取
        from module.base.error_codes import get_error_code_manager
        cangbaoge_delay = get_error_code_manager().get_delay_minutes(6000, is_cloud_mode=skip_json_write)
        logger.info(f"❌ {task} 检测到藏宝阁, {cangbaoge_delay}分钟后再次尝试")
        new_time = datetime.now() + timedelta(minutes=cangbaoge_delay)
    else:
        new_time = task_time  # 任务时间不变

    # 更新 task 的时间
    set_task_datetime(task, new_time)
    print("新时间")
    print(new_time)
    print("旧时间")
    print(task.target_time)
    
    # 只写回执行完毕的单个任务，避免覆盖其他修改
    try:
        # 导入必要的函数
        import sys
        import os
        import json
        gui_path = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        if gui_path not in sys.path:
            sys.path.append(gui_path)
        
        from gui_pyqt_advanced import sorted_queue, task_to_json
        
        # 更新内存中的队列
        for i, queued_task in enumerate(sorted_queue):
            if queued_task.id == task.id and queued_task.server == task.server:
                sorted_queue[i] = task
                break
        
        # 只写回这个特定任务到文件（云端模式跳过）
        if not skip_json_write:
            update_single_task_in_datafile(task)
            logger.info(f"任务 {task.id}({task.server}) 时间已更新并写回 data.json")
        else:
            logger.debug(f"云端模式：跳过写回 data.json，任务 {task.id}({task.server})")
        
    except Exception as e:
        if not skip_json_write:
            logger.error(f"写回 data.json 失败: {e}")
        # 不影响主流程，只记录错误
    
    # 返回任务执行结果
    print(f"DEBUG: processor.py execute()函数完成 ID={task.id}, 结果={result}", flush=True)
    return result


def update_single_task_in_datafile(updated_task):
    """
    只更新data.json中的单个任务，保持其他任务不变
    同时保留最新的寄养相关字段避免被覆盖
    
    Args:
        updated_task: 已更新的任务对象
    """
    import json
    import os
    from gui_pyqt_advanced import task_to_json
    
    data_file = 'C:/data/config/data.json'
    
    # 读取现有的data.json
    if not os.path.exists(data_file):
        logger.error(f"data.json文件不存在: {data_file}")
        return
    
    try:
        with open(data_file, 'r', encoding='utf-8') as f:
            json_data = json.load(f)
        
        # 查找并更新对应的任务
        task_found = False
        for i, task_data in enumerate(json_data):
            details = task_data.get('details', {})
            if (details.get('id') == updated_task.id and 
                task_data.get('server') == updated_task.server):
                
                # 保存当前data.json中的最新寄养字段值
                current_fostered_count = details.get('fostered_count', 0)
                current_lunchbox = details.get('lunchbox', '否')
                current_foster_count = details.get('foster_count', 3)
                
                # 保存跳过时间段配置
                current_skip_periods = task_data.get('skip_periods', [])
                
                # 更新任务对象以保留最新的寄养字段
                if not hasattr(updated_task, 'fostered_count') or updated_task.fostered_count < current_fostered_count:
                    updated_task.fostered_count = current_fostered_count
                if not hasattr(updated_task, 'lunchbox'):
                    updated_task.lunchbox = current_lunchbox
                if not hasattr(updated_task, 'foster_count'):
                    updated_task.foster_count = current_foster_count
                
                # 保留跳过时间段配置（如果任务对象没有或为空）
                if not hasattr(updated_task, 'skip_periods') or not updated_task.skip_periods:
                    updated_task.skip_periods = current_skip_periods
                
                logger.debug(f"保留最新寄养数据: fostered_count={updated_task.fostered_count}, lunchbox={updated_task.lunchbox}")
                
                # 更新任务数据
                json_data[i] = task_to_json(updated_task)
                task_found = True
                logger.info(f"在data.json中找到并更新任务: ID={updated_task.id}, Server={updated_task.server}")
                break
        
        if not task_found:
            logger.warning(f"在data.json中未找到对应任务: ID={updated_task.id}, Server={updated_task.server}")
            # 如果没找到，可能需要添加（取决于业务逻辑）
            return
        
        # 写回更新后的数据
        with open(data_file, 'w', encoding='utf-8') as f:
            json.dump(json_data, f, ensure_ascii=False, indent=4)
        
        logger.info("单个任务已成功写回data.json")
        
    except Exception as e:
        logger.error(f"更新单个任务到data.json失败: {e}")
        raise
