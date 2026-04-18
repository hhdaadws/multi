"""
寄养任务数据持久化模块
用于保存寄养次数等数据到data.json
"""
import json
import threading
from pathlib import Path
from module.base.logger_manager import logger

# 数据文件路径
DATA_FILE = Path('C:/data/config/data.json')

# 线程锁，确保文件操作的线程安全
_file_lock = threading.Lock()


def save_jiyang_data(task_id, fostered_count=None, lunchbox=None):
    """
    保存寄养任务数据到data.json
    
    参数:
        task_id: 任务ID（通常是用户名或唯一标识）
        fostered_count: 已寄养次数
        lunchbox: 午餐盒设置
    """
    with _file_lock:
        try:
            # 读取当前数据
            if not DATA_FILE.exists():
                logger.warning(f"数据文件不存在: {DATA_FILE}")
                return False
                
            with open(DATA_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            # 查找并更新对应任务的数据
            updated = False
            for task in data:
                # 数据结构中details包含了寄养相关字段
                details = task.get('details', {})
                if details:
                    # 使用details中的id作为标识，或者server作为标识
                    task_match = (str(details.get('id', '')) == str(task_id) or 
                                 str(task.get('server', '')) == str(task_id))
                    
                    if task_match:
                        if fostered_count is not None:
                            details['fostered_count'] = fostered_count
                            logger.debug(f"更新任务 {task_id} 的寄养次数: {fostered_count}")
                        
                        if lunchbox is not None:
                            details['lunchbox'] = lunchbox
                            logger.debug(f"更新任务 {task_id} 的午餐盒设置: {lunchbox}")
                        
                        updated = True
                        break
            
            if not updated:
                logger.warning(f"未找到任务ID {task_id} 的数据记录")
                return False
            
            # 写回文件
            with open(DATA_FILE, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
            
            logger.debug(f"成功保存寄养数据: task_id={task_id}")
            return True
            
        except Exception as e:
            logger.error(f"保存寄养数据时出错: {e}")
            return False


def update_fostered_count(ji_obj):
    """
    更新并保存寄养次数
    
    参数:
        ji_obj: 寄养任务对象
    """
    try:
        # 获取任务标识（优先使用id，其次使用server）
        task_id = getattr(ji_obj, 'id', None) or getattr(ji_obj, 'server', None) or getattr(ji_obj, 'username', None)
        
        if not task_id:
            logger.warning("无法确定任务ID，跳过数据保存")
            return False
        
        fostered_count = getattr(ji_obj, 'fostered_count', 0)
        return save_jiyang_data(task_id, fostered_count=fostered_count)
        
    except Exception as e:
        logger.error(f"更新寄养次数时出错: {e}")
        return False


def load_jiyang_data(task_id):
    """
    从data.json加载指定任务的寄养数据
    
    参数:
        task_id: 任务ID
        
    返回:
        dict: 包含lunchbox, foster_count, fostered_count等字段的字典
    """
    with _file_lock:
        try:
            if not DATA_FILE.exists():
                logger.warning(f"数据文件不存在: {DATA_FILE}")
                return {}
                
            with open(DATA_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            for task in data:
                details = task.get('details', {})
                if details:
                    task_match = (str(details.get('id', '')) == str(task_id) or 
                                 str(task.get('server', '')) == str(task_id))
                    
                    if task_match:
                        return {
                            'lunchbox': details.get('lunchbox', '否'),
                            'foster_count': details.get('foster_count', 3),
                            'fostered_count': details.get('fostered_count', 0)
                        }
            
            logger.warning(f"未找到任务ID {task_id} 的数据")
            return {}
            
        except Exception as e:
            logger.error(f"加载寄养数据时出错: {e}")
            return {}


def reset_fostered_count(ji_obj):
    """
    重置寄养次数为0并保存
    
    参数:
        ji_obj: 寄养任务对象
    """
    try:
        ji_obj.fostered_count = 0
        return update_fostered_count(ji_obj)
    except Exception as e:
        logger.error(f"重置寄养次数时出错: {e}")
        return False


# 为了向后兼容，提供一个简单的保存函数
def save_task_data(ji_obj):
    """
    保存任务对象的所有相关数据
    
    参数:
        ji_obj: 寄养任务对象
    """
    return update_fostered_count(ji_obj)