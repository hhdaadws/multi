"""
IPC连接池管理器
管理NemuClient连接，避免重复初始化
"""
import threading
import time
from datetime import datetime
from typing import Dict, Optional
from module.screenshot.nemu_ipc import NemuClient
from module.base.logger_manager import logger


class IPCConnectionPool:
    """IPC连接池，管理NemuClient实例"""
    
    def __init__(self):
        self._connections: Dict[str, dict] = {}
        self._lock = threading.RLock()
        self._last_cleanup = time.time()
        self._cleanup_interval = 300  # 5分钟清理一次闲置连接
        self._idle_timeout = 600  # 10分钟没用的连接将被清理
        
    def get_client(self, nemu_folder: str, instance_id: int, device_logger=None) -> Optional[NemuClient]:
        """
        获取或创建NemuClient实例
        
        Args:
            nemu_folder: MuMu安装路径
            instance_id: 实例ID
            device_logger: 日志记录器
            
        Returns:
            NemuClient实例，如果创建失败则返回None
        """
        cache_key = f"{nemu_folder}_{instance_id}"
        
        with self._lock:
            # 定期清理闲置连接
            self._cleanup_idle_connections()
            
            # 检查缓存
            if cache_key in self._connections:
                conn_info = self._connections[cache_key]
                conn_info['last_used'] = time.time()
                conn_info['use_count'] += 1
                
                # 验证连接是否仍然有效
                client = conn_info['client']
                if self._is_connection_valid(client):
                    logger.debug(f"[IPC连接池] 复用现有连接: {cache_key} (使用次数: {conn_info['use_count']})")
                    return client
                else:
                    # 连接失效，移除并重新创建
                    logger.warning(f"[IPC连接池] 连接失效，重新创建: {cache_key}")
                    del self._connections[cache_key]
            
            # 创建新连接
            try:
                use_logger = device_logger or logger
                client = NemuClient.get_instance(nemu_folder, instance_id, use_logger)
                
                # 尝试连接
                try:
                    client.connect()
                    self._connections[cache_key] = {
                        'client': client,
                        'created_at': time.time(),
                        'last_used': time.time(),
                        'use_count': 1,
                        'nemu_folder': nemu_folder,
                        'instance_id': instance_id
                    }
                    logger.info(f"[IPC连接池] 创建新连接成功: {cache_key}")
                    return client
                except Exception as conn_err:
                    # 连接失败但不是致命错误，返回None让系统降级到ADB
                    logger.debug(f"[IPC连接池] 连接失败，降级到ADB: {cache_key} - {conn_err}")
                    return None
                    
            except Exception as e:
                logger.error(f"[IPC连接池] 创建客户端失败 {cache_key}: {e}")
                return None
    
    def _is_connection_valid(self, client: NemuClient) -> bool:
        """检查连接是否有效"""
        try:
            # 检查连接状态
            if hasattr(client, 'connect_id') and client.connect_id > 0:
                return True
            # 尝试重新连接
            return client.connect()
        except:
            return False
    
    def _cleanup_idle_connections(self):
        """清理闲置的连接"""
        current_time = time.time()
        
        # 检查是否需要清理
        if current_time - self._last_cleanup < self._cleanup_interval:
            return
            
        self._last_cleanup = current_time
        
        # 找出需要清理的连接
        to_remove = []
        for key, conn_info in self._connections.items():
            idle_time = current_time - conn_info['last_used']
            if idle_time > self._idle_timeout:
                to_remove.append(key)
        
        # 清理连接
        for key in to_remove:
            try:
                conn_info = self._connections[key]
                client = conn_info['client']
                if hasattr(client, 'disconnect'):
                    client.disconnect()
                del self._connections[key]
                logger.info(f"[IPC连接池] 清理闲置连接: {key} (闲置 {idle_time:.1f} 秒)")
            except Exception as e:
                logger.error(f"[IPC连接池] 清理连接失败 {key}: {e}")
    
    def release_all(self):
        """释放所有连接"""
        with self._lock:
            for key, conn_info in self._connections.items():
                try:
                    client = conn_info['client']
                    if hasattr(client, 'disconnect'):
                        client.disconnect()
                    logger.info(f"[IPC连接池] 释放连接: {key}")
                except Exception as e:
                    logger.error(f"[IPC连接池] 释放连接失败 {key}: {e}")
            
            self._connections.clear()
    
    def get_stats(self) -> dict:
        """获取连接池统计信息"""
        with self._lock:
            stats = {
                'total_connections': len(self._connections),
                'connections': []
            }
            
            current_time = time.time()
            for key, conn_info in self._connections.items():
                stats['connections'].append({
                    'key': key,
                    'created_at': datetime.fromtimestamp(conn_info['created_at']).strftime('%H:%M:%S'),
                    'last_used': datetime.fromtimestamp(conn_info['last_used']).strftime('%H:%M:%S'),
                    'idle_seconds': int(current_time - conn_info['last_used']),
                    'use_count': conn_info['use_count']
                })
            
            return stats


# 全局连接池实例
_ipc_pool = IPCConnectionPool()


def get_ipc_client(nemu_folder: str, instance_id: int, device_logger=None) -> Optional[NemuClient]:
    """
    获取IPC客户端（使用连接池）
    
    Args:
        nemu_folder: MuMu安装路径
        instance_id: 实例ID
        device_logger: 日志记录器
        
    Returns:
        NemuClient实例
    """
    return _ipc_pool.get_client(nemu_folder, instance_id, device_logger)


def release_all_ipc_connections():
    """释放所有IPC连接"""
    _ipc_pool.release_all()


def get_ipc_pool_stats() -> dict:
    """获取IPC连接池统计信息"""
    return _ipc_pool.get_stats()