"""
任务完成前截图保存功能
在关闭阴阳师之前保存截图到指定目录
"""
import os
import cv2
import numpy as np
from datetime import datetime
from PIL import Image
from module.base.method.adb import screenshot, get_current_adb_device


def save_final_screenshot(task_id, task_type="unknown"):
    """
    保存任务完成前的最终截图
    
    Args:
        task_id: 任务ID (用户ID)
        task_type: 任务类型 ("jiyang"/"fangka")
    
    Returns:
        str: 保存的截图路径，如果失败则返回None
    """
    try:
        # 创建保存目录
        base_dir = "C:/data/img_log"
        task_dir = os.path.join(base_dir, str(task_id))
        os.makedirs(task_dir, exist_ok=True)
        
        # 获取当前设备ID
        device_id = get_current_adb_device()
        device_port = device_id.split(':')[-1] if ':' in device_id else device_id
        
        # 生成文件名
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"final_{task_type}_device_{device_port}_{timestamp}.png"
        filepath = os.path.join(task_dir, filename)
        
        # 截图并保存
        img = screenshot()
        if img is not None:
            # 检查img类型并转换
            if isinstance(img, np.ndarray):
                try:
                    # 如果是numpy数组，转换为PIL Image
                    # 假设是BGR格式（OpenCV默认），转换为RGB
                    if len(img.shape) == 3:
                        img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                    else:
                        img_rgb = img
                    pil_img = Image.fromarray(img_rgb.astype(np.uint8))
                    pil_img.save(filepath)
                except Exception as e:
                    print(f"❌ 转换numpy数组到PIL图片失败: {e}, img.shape={img.shape}, img.dtype={img.dtype}")
                    return None
            elif hasattr(img, 'save'):
                # 如果已经是PIL Image或有save方法，直接保存
                img.save(filepath)
            else:
                print(f"❌ 不支持的图片格式: {type(img)}")
                return None
                
            print(f"✅ 任务完成截图已保存: {filepath}")
            return filepath
        else:
            print("❌ 截图失败，无法保存最终截图")
            return None
            
    except Exception as e:
        print(f"❌ 保存最终截图失败: {e}")
        return None


def save_task_progress_screenshot(task_id, stage_name, task_type="unknown"):
    """
    保存任务过程中的关键节点截图
    
    Args:
        task_id: 任务ID
        stage_name: 阶段名称 (如: "start", "login", "complete")
        task_type: 任务类型
    
    Returns:
        str: 保存的截图路径，如果失败则返回None
    """
    try:
        # 创建保存目录
        base_dir = "C:/data/img_log"
        task_dir = os.path.join(base_dir, str(task_id))
        os.makedirs(task_dir, exist_ok=True)
        
        # 获取当前设备ID
        device_id = get_current_adb_device()
        device_port = device_id.split(':')[-1] if ':' in device_id else device_id
        
        # 生成文件名
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{stage_name}_{task_type}_device_{device_port}_{timestamp}.png"
        filepath = os.path.join(task_dir, filename)
        
        # 截图并保存
        img = screenshot()
        if img is not None:
            # 检查img类型并转换
            if isinstance(img, np.ndarray):
                try:
                    # 如果是numpy数组，转换为PIL Image
                    if len(img.shape) == 3:
                        img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                    else:
                        img_rgb = img
                    pil_img = Image.fromarray(img_rgb.astype(np.uint8))
                    pil_img.save(filepath)
                except Exception as e:
                    print(f"❌ 转换numpy数组到PIL图片失败: {e}, img.shape={img.shape}, img.dtype={img.dtype}")
                    return None
            elif hasattr(img, 'save'):
                # 如果已经是PIL Image或有save方法，直接保存
                img.save(filepath)
            else:
                print(f"❌ 不支持的图片格式: {type(img)}")
                return None
                
            print(f"📸 任务节点截图已保存: {stage_name} -> {filepath}")
            return filepath
        else:
            print(f"❌ {stage_name} 阶段截图失败")
            return None
            
    except Exception as e:
        print(f"❌ 保存 {stage_name} 阶段截图失败: {e}")
        return None


def cleanup_old_screenshots(task_id, max_files=50):
    """
    清理旧的截图文件，保留最新的指定数量
    
    Args:
        task_id: 任务ID  
        max_files: 保留的最大文件数
    """
    try:
        task_dir = os.path.join("C:/data/img_log", str(task_id))
        if not os.path.exists(task_dir):
            return
        
        # 获取所有png文件
        files = []
        for filename in os.listdir(task_dir):
            if filename.endswith('.png'):
                filepath = os.path.join(task_dir, filename)
                mtime = os.path.getmtime(filepath)
                files.append((filepath, mtime))
        
        # 按修改时间排序，保留最新的文件
        files.sort(key=lambda x: x[1], reverse=True)
        
        # 删除超出数量的旧文件
        if len(files) > max_files:
            for filepath, _ in files[max_files:]:
                try:
                    os.remove(filepath)
                    print(f"🗑️ 已删除旧截图: {os.path.basename(filepath)}")
                except Exception as e:
                    print(f"❌ 删除旧截图失败: {e}")
                    
    except Exception as e:
        print(f"❌ 清理旧截图失败: {e}")