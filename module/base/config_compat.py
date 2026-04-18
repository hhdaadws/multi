"""
配置兼容层 - 提供settings.txt和GUI配置的统一访问接口
当settings.txt不存在或读取失败时，自动从GUI配置读取
"""

import os
import json
from typing import Any, Dict, Optional

# GUI配置文件路径（统一使用multi_emulator_config.json）
GUI_CONFIG_PATH = 'C:/data/config/multi_emulator_config.json'
SETTINGS_TXT_PATH = 'C:/data/config/setting.txt'

class ConfigCompat:
    """配置兼容类，提供统一的配置访问接口"""
    
    @staticmethod
    def load_gui_config() -> Dict[str, Any]:
        """加载GUI配置"""
        try:
            if os.path.exists(GUI_CONFIG_PATH):
                with open(GUI_CONFIG_PATH, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception:
            pass
        return {}
    
    @staticmethod
    def load_settings_txt() -> Dict[str, Any]:
        """加载settings.txt配置"""
        variables = {}
        try:
            if os.path.exists(SETTINGS_TXT_PATH):
                with open(SETTINGS_TXT_PATH, 'r', encoding='utf-8') as file:
                    lines = file.readlines()
                for line in lines:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        try:
                            exec(line, {}, variables)
                        except:
                            pass
        except Exception:
            pass
        
        # 如果settings.txt不存在或为空，提供默认值
        if not variables:
            variables = {
                'adb_path': 'adb',
                'push_id': '127.0.0.1:16416',
                'pull_id': '',
                'base_url': '122.51.151.73:8000'
            }
        
        return variables
    
    @staticmethod
    def get_config_value(key: str, default: Any = None) -> Any:
        """
        获取配置值，只从multi_emulator_config.json读取
        不再回退到settings.txt
        """
        # 只从GUI配置（multi_emulator_config.json）读取
        gui_config = ConfigCompat.load_gui_config()
        
        # 映射表：settings.txt的key -> GUI配置的路径
        key_mapping = {
            # 基础配置
            'base_url': 'general.base_url',
            'adb_path': 'general.adb_path',
            
            # IPC配置
            'ipc_instance_id': 'general.ipc_instance_id',
            'nemu_folder': 'general.nemu_folder',
            'ipc_dll_path': 'general.ipc_dll_path',
            
            # 游戏配置
            'startyys_type': 'game.startyys_type',
            'cross_server_swipe_count': 'game.cross_server_swipe_count',
            'local_server_swipe_count': 'game.local_server_swipe_count',
            'enable_4x_jiyang': 'game.enable_4x_jiyang',
            
            # 延时配置
            'delay_success': 'delays.success',
            'delay_no_target': 'delays.no_target',
            'delay_kicked': 'delays.kicked',
            'delay_time_limit': 'delays.time_limit',
            'delay_invalid': 'delays.invalid',
            'delay_error': 'delays.error',
            'delay_tuiliao': 'delays.tuiliao',
            # 新增 4 个错误码延迟映射
            'delay_fangka_error': 'delays.fangka_error',
            'delay_wrong_server': 'delays.wrong_server',
            'delay_treasure_pavilion': 'delays.treasure_pavilion',
            'delay_timeout': 'delays.timeout',
            # 放卡特定延迟映射
            'delay_fangka_no_card': 'delays.fangka_no_card',
            'delay_fangka_over_high': 'delays.fangka_over_high',
            'delay_fangka_over_low': 'delays.fangka_over_low',
            'delay_fangka_unload_fail': 'delays.fangka_unload_fail',
            'delay_fangka_ocr_fail': 'delays.fangka_ocr_fail',
            'delay_fangka_screenshot_fail': 'delays.fangka_screenshot_fail',
            'delay_fangka_check_error': 'delays.fangka_check_error',
            'delay_fangka_user_cancel': 'delays.fangka_user_cancel',
            # 滑动延迟
            'delay_swipe': 'delays.swipe',
            'delay_swipe_cross': 'delays.swipe_cross',
            'delay_swipe_local': 'delays.swipe_local',
            'delay_swipe_fast': 'delays.swipe_fast',
            
            # 截图方式
            'screenshot_method': 'general.screenshot_method',
        }
        
        # 如果有映射，使用映射后的路径
        if key in key_mapping:
            gui_path = key_mapping[key]
            value = ConfigCompat._get_nested_value(gui_config, gui_path)
            if value is not None:
                return value
        
        # 尝试直接从GUI配置获取（使用点分路径）
        value = ConfigCompat._get_nested_value(gui_config, key)
        if value is not None:
            return value
        
        # 不再从settings.txt读取，直接返回默认值
        return default
    
    @staticmethod
    def _get_nested_value(config: Dict[str, Any], path: str) -> Optional[Any]:
        """从嵌套字典中获取值"""
        keys = path.split('.')
        value = config
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return None
        return value
    
    @staticmethod
    def get_all_variables() -> Dict[str, Any]:
        """
        获取所有配置变量（兼容旧代码）
        返回合并后的配置字典
        """
        # 先加载settings.txt
        variables = ConfigCompat.load_settings_txt()
        
        # 再加载GUI配置并合并
        gui_config = ConfigCompat.load_gui_config()
        
        # 将GUI配置展平并合并到variables
        if gui_config:
            # 通用配置
            if 'general' in gui_config:
                for key, value in gui_config['general'].items():
                    # 映射回settings.txt的key名称
                    if key == 'base_url':
                        variables['base_url'] = value
                    elif key == 'adb_path':
                        variables['adb_path'] = value
                    elif key == 'ipc_instance_id':
                        variables['ipc_instance_id'] = value
                    elif key == 'nemu_folder':
                        variables['nemu_folder'] = value
                    elif key == 'screenshot_method':
                        variables['screenshot_method'] = value
                        # 根据截图方式设置use_ipc_screenshot
                        variables['use_ipc_screenshot'] = 'True' if value == 'IPC' else 'False'
            
            # 游戏配置
            if 'game' in gui_config:
                for key, value in gui_config['game'].items():
                    variables[key] = value
            
            # 延时配置
            if 'delays' in gui_config:
                for key, value in gui_config['delays'].items():
                    variables[f'delay_{key}'] = value
        
        return variables


# 提供向后兼容的函数
def load_variables_from_txt():
    """向后兼容函数，供旧代码调用"""
    return ConfigCompat.get_all_variables()

def get_config_value(key: str, default: Any = None) -> Any:
    """获取配置值的便捷函数"""
    return ConfigCompat.get_config_value(key, default)