#!/usr/bin/env python3
"""
启动外部扫码服务
用于云端模式下的自动扫码任务处理
"""
import sys
import os
import time
import threading

# 添加项目路径
sys.path.insert(0, os.path.dirname(__file__))

def start_external_scan_service():
    """启动外部扫码服务"""
    try:
        from module.jiyang.external_scan_handler import ExternalScanHandler
        
        print("正在启动外部扫码任务处理器...")
        
        # 创建处理器实例
        handler = ExternalScanHandler()
        
        print("外部扫码任务处理器已创建")
        print("按 Ctrl+C 停止服务")
        
        # 启动扫码任务循环
        try:
            handler.run_scan_loop()
        except KeyboardInterrupt:
            print("\n收到停止信号，正在关闭...")
            handler.stop()
            print("外部扫码服务已停止")
            
    except ImportError as e:
        print(f"导入外部扫码处理器失败: {e}")
        print("可能是因为缺少OCR相关依赖")
        print("请确保已正确安装所有依赖包")
        return False
    except Exception as e:
        print(f"启动外部扫码服务失败: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    return True

def test_service_availability():
    """测试服务可用性（不启动完整服务）"""
    try:
        # 测试基础连接
        import requests
        
        admin_code = "a1e6b41730c14a34"
        base_url = "http://122.51.151.73:8000"
        
        url = f"{base_url}/api/external/{admin_code}/scan/next/"
        
        print("测试API连接...")
        response = requests.get(url, timeout=5)
        
        if response.status_code in [200, 204]:
            print("API连接正常")
            return True
        else:
            print(f"API连接异常: {response.status_code}")
            return False
            
    except requests.exceptions.RequestException as e:
        print(f"API连接失败: {e}")
        print("请确保后端服务运行在 http://122.51.151.73:8000")
        return False
    except Exception as e:
        print(f"测试失败: {e}")
        return False

if __name__ == "__main__":
    print("外部扫码服务启动器")
    print("=" * 40)
    
    # 首先测试服务可用性
    if not test_service_availability():
        print("服务可用性测试失败，请检查后端API服务是否正常运行")
        sys.exit(1)
    
    print("服务可用性测试通过")
    print("=" * 40)
    
    # 启动完整服务
    success = start_external_scan_service()
    
    if not success:
        sys.exit(1)