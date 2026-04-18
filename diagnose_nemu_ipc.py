#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NemuIPC 诊断脚本
用于诊断 MuMu Player 12 IPC 连接问题
"""

import os
import sys
import ctypes
import subprocess
import json
from pathlib import Path

def print_header(title):
    """打印标题"""
    print("=" * 50)
    print(f" {title}")
    print("=" * 50)

def check_system_info():
    """检查系统信息"""
    print_header("系统信息")
    print(f"Python 版本: {sys.version}")
    print(f"系统架构: {sys.platform}")
    print(f"Python 架构: {'64位' if sys.maxsize > 2**32 else '32位'}")
    print()

def find_mumu_installations():
    """查找 MuMu 安装目录"""
    print_header("查找 MuMu 安装目录")
    
    possible_paths = [
        r"C:\Program Files\Netease\MuMuPlayer-12.0",
        r"C:\Program Files (x86)\Netease\MuMuPlayer-12.0",
        r"D:\Program Files\Netease\MuMuPlayer-12.0",
        r"D:\Program Files (x86)\Netease\MuMuPlayer-12.0",
        r"C:\MuMuPlayer-12.0",
        r"D:\MuMuPlayer-12.0",
    ]
    
    found_paths = []
    for path in possible_paths:
        if os.path.exists(path):
            print(f"✅ 找到安装目录: {path}")
            found_paths.append(path)
        else:
            print(f"❌ 未找到: {path}")
    
    # 尝试从注册表查找
    try:
        import winreg
        print("\n检查注册表...")
        key_paths = [
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"
        ]
        
        for key_path in key_paths:
            try:
                key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path)
                i = 0
                while True:
                    try:
                        subkey_name = winreg.EnumKey(key, i)
                        subkey = winreg.OpenKey(key, subkey_name)
                        try:
                            name = winreg.QueryValueEx(subkey, "DisplayName")[0]
                            if "MuMu" in name or "mumu" in name.lower():
                                try:
                                    install_location = winreg.QueryValueEx(subkey, "InstallLocation")[0]
                                    print(f"✅ 注册表找到: {name} -> {install_location}")
                                    if install_location not in found_paths:
                                        found_paths.append(install_location)
                                except FileNotFoundError:
                                    pass
                        except FileNotFoundError:
                            pass
                        winreg.CloseKey(subkey)
                        i += 1
                    except OSError:
                        break
                winreg.CloseKey(key)
            except FileNotFoundError:
                continue
    except ImportError:
        print("无法导入 winreg 模块，跳过注册表检查")
    
    print(f"\n总共找到 {len(found_paths)} 个可能的安装目录")
    return found_paths

def check_dll_files(install_paths):
    """检查 DLL 文件"""
    print_header("检查 IPC DLL 文件")
    
    dll_relative_paths = [
        './shell/sdk/external_renderer_ipc.dll',
        './nx_device/12.0/shell/sdk/external_renderer_ipc.dll', 
        './nx_main/sdk/external_renderer_ipc.dll'
    ]
    
    found_dlls = []
    
    for install_path in install_paths:
        print(f"\n检查安装目录: {install_path}")
        for rel_path in dll_relative_paths:
            dll_path = os.path.abspath(os.path.join(install_path, rel_path))
            if os.path.exists(dll_path):
                print(f"  ✅ 找到 DLL: {dll_path}")
                found_dlls.append(dll_path)
                
                # 检查文件大小
                size = os.path.getsize(dll_path)
                print(f"     文件大小: {size} 字节")
                
                # 检查文件修改时间
                import time
                mtime = os.path.getmtime(dll_path)
                mtime_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mtime))
                print(f"     修改时间: {mtime_str}")
            else:
                print(f"  ❌ 未找到: {rel_path}")
    
    return found_dlls

def test_dll_loading(dll_paths):
    """测试 DLL 加载"""
    print_header("测试 DLL 加载")
    
    loadable_dlls = []
    
    for dll_path in dll_paths:
        print(f"\n测试加载: {dll_path}")
        try:
            lib = ctypes.CDLL(dll_path)
            print("  ✅ 加载成功")
            loadable_dlls.append(dll_path)
            
            # 尝试获取一些基本函数
            try:
                if hasattr(lib, 'nemu_ipc_get_display_count'):
                    print("  ✅ 找到 nemu_ipc_get_display_count 函数")
                else:
                    print("  ❌ 未找到 nemu_ipc_get_display_count 函数")
                    
                if hasattr(lib, 'nemu_capture_display'):
                    print("  ✅ 找到 nemu_capture_display 函数")
                else:
                    print("  ❌ 未找到 nemu_capture_display 函数")
            except Exception as e:
                print(f"  ⚠️ 检查函数时出错: {e}")
                
        except OSError as e:
            print(f"  ❌ 加载失败: {e}")
        except Exception as e:
            print(f"  ❌ 未知错误: {e}")
    
    return loadable_dlls

def check_mumu_processes():
    """检查 MuMu 进程"""
    print_header("检查 MuMu 进程")
    
    try:
        result = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq NemuPlayer.exe'], 
                              capture_output=True, text=True, encoding='gbk')
        if 'NemuPlayer.exe' in result.stdout:
            print("✅ MuMu 主进程正在运行")
            print(result.stdout)
        else:
            print("❌ MuMu 主进程未运行")
            
        result = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq NemuHeadless.exe'], 
                              capture_output=True, text=True, encoding='gbk')
        if 'NemuHeadless.exe' in result.stdout:
            print("✅ MuMu 后台进程正在运行")
        else:
            print("❌ MuMu 后台进程未运行")
            
    except Exception as e:
        print(f"检查进程时出错: {e}")

def check_adb_connection():
    """检查 ADB 连接"""
    print_header("检查 ADB 连接")
    
    try:
        result = subprocess.run(['adb', 'devices'], capture_output=True, text=True)
        print("ADB 设备列表:")
        print(result.stdout)
        
        if '127.0.0.1:16416' in result.stdout:
            print("✅ 找到 MuMu 设备连接 (127.0.0.1:16416)")
        else:
            print("❌ 未找到 MuMu 设备连接")
            
    except FileNotFoundError:
        print("❌ ADB 命令未找到，请确保 ADB 已安装并添加到 PATH")
    except Exception as e:
        print(f"检查 ADB 时出错: {e}")

def test_config_loading():
    """测试配置加载"""
    print_header("测试配置文件")
    
    config_paths = [
        "C:/data/config/setting.txt",
        "C:/data/config/web.txt", 
        "C:/data/config/log.txt"
    ]
    
    for config_path in config_paths:
        if os.path.exists(config_path):
            print(f"✅ 配置文件存在: {config_path}")
            try:
                with open(config_path, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        print(f"   内容长度: {len(content)} 字符")
                    else:
                        print("   ⚠️ 文件为空")
            except Exception as e:
                print(f"   ❌ 读取失败: {e}")
        else:
            print(f"❌ 配置文件不存在: {config_path}")

def generate_fix_suggestions(found_paths, loadable_dlls):
    """生成修复建议"""
    print_header("修复建议")
    
    if not found_paths:
        print("1. ❌ 未找到 MuMu Player 12 安装目录")
        print("   建议: 重新安装 MuMu Player 12，版本需 >= 3.8.13")
        return
        
    if not loadable_dlls:
        print("1. ❌ 未找到可用的 IPC DLL 文件")
        print("   建议:")
        print("   - 确保 MuMu Player 12 版本 >= 3.8.13")
        print("   - 尝试重新安装 MuMu Player 12")
        print("   - 检查安装目录是否完整")
        return
    
    print("✅ 诊断通过！找到可用的配置:")
    for i, dll in enumerate(loadable_dlls, 1):
        print(f"{i}. DLL路径: {dll}")
    
    print("\n建议在代码中使用以下路径:")
    print(f"nemu_folder = r'{os.path.dirname(os.path.dirname(os.path.dirname(loadable_dlls[0])))}'")

def main():
    """主函数"""
    print("MuMu Player 12 NemuIPC 连接诊断工具")
    print("=" * 50)
    
    # 系统信息
    check_system_info()
    
    # 查找安装目录
    install_paths = find_mumu_installations()
    
    # 检查 DLL 文件
    dll_paths = check_dll_files(install_paths)
    
    # 测试 DLL 加载
    loadable_dlls = test_dll_loading(dll_paths)
    
    # 检查进程
    check_mumu_processes()
    
    # 检查 ADB
    check_adb_connection()
    
    # 检查配置
    test_config_loading()
    
    # 生成建议
    generate_fix_suggestions(install_paths, loadable_dlls)
    
    print("\n诊断完成！")

if __name__ == "__main__":
    main()