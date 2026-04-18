"""
账号日志记录器（向后兼容包装器）
实际日志输出由 unified_logger 统一处理
"""
from module.base.unified_logger import (
    get_unified_logger,
    set_thread_context,
    log_context,
)

# 获取统一日志实例
_unified_logger = get_unified_logger()


class AccountLogger:
    """账号专属日志记录器（包装器）

    保持原有接口不变，内部使用 unified_logger 输出
    """

    def __init__(self, account_id):
        self.account_id = str(account_id)

    def log_jiyang_result(self, result_code, details=None):
        """记录寄养结果"""
        # 结果映射
        result_map = {
            0: "寄养成功",
            1: "未找到合适目标",
            2: "账号被挤下线",
            76: "找到76勾玉",
            151: "找到151体力",
            1000: "登录失败",
            2000: "用户登录失效",
            3000: "账号被封或异常"
        }

        result_text = result_map.get(result_code, f"未知错误({result_code})")

        # 使用上下文输出到统一日志
        with log_context(account_id=self.account_id):
            detail_str = f" 详情: {details}" if details else ""
            _unified_logger.info(f"寄养结果: {result_text} (code={result_code}){detail_str}")

    def log_jiyang_start(self, mode, server, target_info=None):
        """记录寄养开始"""
        with log_context(account_id=self.account_id):
            target_str = f" 目标: {target_info}" if target_info else ""
            _unified_logger.info(f"寄养开始 - 模式: {mode}, 服务器: {server}{target_str}")

    def log_jiyang_process(self, action, info=None):
        """记录寄养过程中的关键步骤"""
        with log_context(account_id=self.account_id):
            info_str = f" - {info}" if info else ""
            _unified_logger.info(f"寄养进度: {action}{info_str}")

    def log_custom(self, event, details=None):
        """记录自定义事件"""
        with log_context(account_id=self.account_id):
            detail_str = f" - {details}" if details else ""
            _unified_logger.info(f"{event}{detail_str}")

    def get_recent_logs(self, limit=50):
        """获取最近的日志记录（已废弃，返回空列表）"""
        # 统一日志不再按账号分文件，此功能已废弃
        return []

    def get_stats(self):
        """获取账号统计信息（已废弃，返回空统计）"""
        # 统一日志不再按账号分文件，此功能已废弃
        return {
            "total": 0,
            "success": 0,
            "failed": 0,
            "no_target": 0,
            "kicked": 0,
            "success_rate": 0.0
        }

    def clear_old_logs(self, days=30):
        """清理旧日志（已废弃，无操作）"""
        # 统一日志不再按账号分文件，此功能已废弃
        pass

    def flush(self):
        """刷新缓冲区（已废弃，无操作）"""
        # 统一日志自动管理缓冲
        pass


# 全局实例管理
_account_loggers = {}


def get_account_logger(account_id):
    """获取账号日志记录器实例（向后兼容）"""
    account_id = str(account_id)

    if account_id not in _account_loggers:
        _account_loggers[account_id] = AccountLogger(account_id)

    return _account_loggers[account_id]
