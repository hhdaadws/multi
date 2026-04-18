"""
性能监控器模块 - 实时监控和分析系统性能
"""

import time
import threading
import json
import os
from typing import Dict, List, Any, Optional, Callable
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
from collections import deque
import statistics

from module.base.logger_manager import logger


@dataclass
class PerformanceMetric:
    """性能指标"""
    name: str
    value: float
    unit: str
    timestamp: datetime
    
    def to_dict(self) -> dict:
        """转换为字典"""
        return {
            "name": self.name,
            "value": self.value,
            "unit": self.unit,
            "timestamp": self.timestamp.isoformat()
        }


@dataclass
class PerformanceReport:
    """性能报告"""
    period_start: datetime
    period_end: datetime
    metrics: Dict[str, Dict[str, Any]]
    alerts: List[str]
    recommendations: List[str]
    
    def to_json(self) -> str:
        """转换为JSON"""
        return json.dumps({
            "period_start": self.period_start.isoformat(),
            "period_end": self.period_end.isoformat(),
            "metrics": self.metrics,
            "alerts": self.alerts,
            "recommendations": self.recommendations
        }, indent=2, ensure_ascii=False)


class MetricCollector:
    """指标收集器"""
    
    def __init__(self, name: str, max_history: int = 100):
        self.name = name
        self.history = deque(maxlen=max_history)
        self.lock = threading.Lock()
        
        # 统计数据
        self.total_count = 0
        self.total_value = 0
        self.min_value = float('inf')
        self.max_value = float('-inf')
        
    def add(self, value: float):
        """添加指标值"""
        with self.lock:
            metric = PerformanceMetric(
                name=self.name,
                value=value,
                unit=self._get_unit(),
                timestamp=datetime.now()
            )
            
            self.history.append(metric)
            self.total_count += 1
            self.total_value += value
            self.min_value = min(self.min_value, value)
            self.max_value = max(self.max_value, value)
    
    def _get_unit(self) -> str:
        """获取单位"""
        if "time" in self.name.lower() or "latency" in self.name.lower():
            return "ms"
        elif "rate" in self.name.lower() or "ratio" in self.name.lower():
            return "%"
        elif "count" in self.name.lower():
            return ""
        elif "size" in self.name.lower() or "memory" in self.name.lower():
            return "MB"
        else:
            return ""
    
    def get_statistics(self) -> Dict[str, float]:
        """获取统计信息"""
        with self.lock:
            if not self.history:
                return {
                    "avg": 0,
                    "min": 0,
                    "max": 0,
                    "median": 0,
                    "stddev": 0,
                    "count": 0
                }
            
            values = [m.value for m in self.history]
            
            return {
                "avg": statistics.mean(values),
                "min": min(values),
                "max": max(values),
                "median": statistics.median(values),
                "stddev": statistics.stdev(values) if len(values) > 1 else 0,
                "count": len(values),
                "total": self.total_value
            }
    
    def get_recent(self, seconds: int = 60) -> List[PerformanceMetric]:
        """获取最近的指标"""
        with self.lock:
            cutoff = datetime.now() - timedelta(seconds=seconds)
            return [m for m in self.history if m.timestamp > cutoff]
    
    def clear(self):
        """清空历史"""
        with self.lock:
            self.history.clear()


class PerformanceMonitor:
    """性能监控器"""
    
    def __init__(self, config_path: str = "C:/data/config/performance_config.json"):
        self.config_path = config_path
        self.config = self._load_config()
        
        # 指标收集器
        self.collectors: Dict[str, MetricCollector] = {}
        self.collectors_lock = threading.Lock()
        
        # 监控线程
        self.monitoring = False
        self.monitor_thread = None
        
        # 警报阈值
        self.alert_thresholds = self.config.get("alert_thresholds", {})
        
        # 回调函数
        self.alert_callbacks: List[Callable] = []
        
        # 初始化默认收集器
        self._init_default_collectors()
        
    def _load_config(self) -> dict:
        """加载配置"""
        default_config = {
            "enabled": True,
            "monitor_interval": 5,  # 秒
            "max_history": 1000,
            "alert_thresholds": {
                "screenshot_time_avg": 1000,  # 平均截图时间超过1秒
                "cache_hit_rate_l1": 0.3,  # L1缓存命中率低于30%
                "cache_hit_rate_overall": 0.5,  # 总体缓存命中率低于50%
                "match_time_avg": 500,  # 平均匹配时间超过500ms
                "memory_usage": 500  # 内存使用超过500MB
            },
            "auto_optimize": True,
            "report_interval": 300  # 5分钟生成一次报告
        }
        
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    loaded_config = json.load(f)
                    default_config.update(loaded_config)
            except Exception as e:
                logger.error(f"加载性能配置失败: {e}")
        
        return default_config
    
    def _save_config(self):
        """保存配置"""
        try:
            os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=4, ensure_ascii=False)
        except Exception as e:
            logger.error(f"保存性能配置失败: {e}")
    
    def _init_default_collectors(self):
        """初始化默认收集器"""
        default_collectors = [
            "screenshot_time",
            "match_time",
            "cache_hit_rate_l1",
            "cache_hit_rate_l2",
            "cache_hit_rate_overall",
            "memory_usage",
            "cpu_usage",
            "task_success_rate",
            "task_completion_time"
        ]
        
        for name in default_collectors:
            self.add_collector(name)
    
    def add_collector(self, name: str, max_history: int = None) -> MetricCollector:
        """添加指标收集器"""
        with self.collectors_lock:
            if name not in self.collectors:
                max_history = max_history or self.config.get("max_history", 1000)
                self.collectors[name] = MetricCollector(name, max_history)
            return self.collectors[name]
    
    def record(self, metric_name: str, value: float):
        """记录指标"""
        collector = self.add_collector(metric_name)
        collector.add(value)
        
        # 检查警报
        self._check_alerts(metric_name, value)
    
    def record_timing(self, metric_name: str):
        """记录时间的上下文管理器"""
        class TimingContext:
            def __init__(self, monitor, name):
                self.monitor = monitor
                self.name = name
                self.start_time = None
                
            def __enter__(self):
                self.start_time = time.time()
                return self
                
            def __exit__(self, exc_type, exc_val, exc_tb):
                if self.start_time:
                    elapsed_ms = (time.time() - self.start_time) * 1000
                    self.monitor.record(self.name, elapsed_ms)
        
        return TimingContext(self, metric_name)
    
    def start_monitoring(self):
        """启动监控"""
        if self.monitoring:
            return
        
        self.monitoring = True
        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitor_thread.start()
        logger.info("性能监控已启动")
    
    def stop_monitoring(self):
        """停止监控"""
        self.monitoring = False
        if self.monitor_thread:
            self.monitor_thread.join(timeout=5)
        logger.info("性能监控已停止")
    
    def _monitor_loop(self):
        """监控循环"""
        last_report_time = datetime.now()
        
        while self.monitoring:
            try:
                # 收集系统指标
                self._collect_system_metrics()
                
                # 检查是否需要生成报告
                if (datetime.now() - last_report_time).seconds >= self.config.get("report_interval", 300):
                    report = self.generate_report()
                    self._save_report(report)
                    last_report_time = datetime.now()
                
                # 自动优化
                if self.config.get("auto_optimize", True):
                    self._auto_optimize()
                
                # 等待下一次循环
                time.sleep(self.config.get("monitor_interval", 5))
                
            except Exception as e:
                logger.error(f"监控循环错误: {e}")
    
    def _collect_system_metrics(self):
        """收集系统指标"""
        try:
            # 收集内存使用
            import psutil
            process = psutil.Process()
            memory_mb = process.memory_info().rss / 1024 / 1024
            self.record("memory_usage", memory_mb)
            
            # 收集CPU使用率
            cpu_percent = process.cpu_percent(interval=0.1)
            self.record("cpu_usage", cpu_percent)
            
        except Exception as e:
            logger.debug(f"收集系统指标失败: {e}")
    
    def _check_alerts(self, metric_name: str, value: float):
        """检查警报"""
        # 检查阈值
        threshold_key = f"{metric_name}_avg"
        if threshold_key in self.alert_thresholds:
            collector = self.collectors.get(metric_name)
            if collector:
                stats = collector.get_statistics()
                if stats["avg"] > self.alert_thresholds[threshold_key]:
                    alert = f"性能警报: {metric_name}平均值({stats['avg']:.2f})超过阈值({self.alert_thresholds[threshold_key]})"
                    logger.warning(alert)
                    
                    # 触发回调
                    for callback in self.alert_callbacks:
                        try:
                            callback(alert, metric_name, stats["avg"])
                        except Exception as e:
                            logger.error(f"警报回调失败: {e}")
    
    def _auto_optimize(self):
        """自动优化"""
        try:
            # 获取各项指标
            screenshot_stats = self.get_statistics("screenshot_time")
            cache_stats_l1 = self.get_statistics("cache_hit_rate_l1")
            cache_stats_overall = self.get_statistics("cache_hit_rate_overall")
            
            recommendations = []
            
            # 截图优化建议
            if screenshot_stats and screenshot_stats["avg"] > 500:
                recommendations.append("截图速度慢，建议运行基准测试选择更快的截图方式")
            
            # 缓存优化建议
            if cache_stats_l1 and cache_stats_l1["avg"] < 0.3:
                recommendations.append("L1缓存命中率低，建议增加缓存TTL或缓存大小")
            
            if cache_stats_overall and cache_stats_overall["avg"] < 0.5:
                recommendations.append("总体缓存命中率低，建议优化缓存策略")
            
            # 记录建议
            if recommendations:
                logger.info("性能优化建议: " + "; ".join(recommendations))
                
        except Exception as e:
            logger.error(f"自动优化失败: {e}")
    
    def get_statistics(self, metric_name: str) -> Optional[Dict[str, float]]:
        """获取指标统计"""
        collector = self.collectors.get(metric_name)
        if collector:
            return collector.get_statistics()
        return None
    
    def get_all_statistics(self) -> Dict[str, Dict[str, float]]:
        """获取所有指标统计"""
        with self.collectors_lock:
            return {
                name: collector.get_statistics()
                for name, collector in self.collectors.items()
            }
    
    def generate_report(self, period_minutes: int = 5) -> PerformanceReport:
        """生成性能报告"""
        period_end = datetime.now()
        period_start = period_end - timedelta(minutes=period_minutes)
        
        # 收集指标
        metrics = {}
        alerts = []
        recommendations = []
        
        for name, collector in self.collectors.items():
            stats = collector.get_statistics()
            metrics[name] = stats
            
            # 检查警报
            threshold_key = f"{name}_avg"
            if threshold_key in self.alert_thresholds:
                if stats["avg"] > self.alert_thresholds[threshold_key]:
                    alerts.append(f"{name}超过阈值: {stats['avg']:.2f} > {self.alert_thresholds[threshold_key]}")
        
        # 生成建议
        if metrics.get("screenshot_time", {}).get("avg", 0) > 500:
            recommendations.append("优化截图方式或使用缓存")
        
        if metrics.get("cache_hit_rate_overall", {}).get("avg", 1) < 0.5:
            recommendations.append("增加缓存大小或TTL")
        
        if metrics.get("memory_usage", {}).get("max", 0) > 1000:
            recommendations.append("内存使用过高，建议清理缓存或优化内存使用")
        
        return PerformanceReport(
            period_start=period_start,
            period_end=period_end,
            metrics=metrics,
            alerts=alerts,
            recommendations=recommendations
        )
    
    def _save_report(self, report: PerformanceReport):
        """保存报告"""
        try:
            report_dir = "C:/data/performance_reports/"
            os.makedirs(report_dir, exist_ok=True)
            
            filename = f"report_{report.period_end.strftime('%Y%m%d_%H%M%S')}.json"
            filepath = os.path.join(report_dir, filename)
            
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(report.to_json())
            
            logger.debug(f"性能报告已保存: {filepath}")
            
        except Exception as e:
            logger.error(f"保存性能报告失败: {e}")
    
    def reset_statistics(self):
        """重置统计"""
        with self.collectors_lock:
            for collector in self.collectors.values():
                collector.clear()
        logger.info("性能统计已重置")
    
    def add_alert_callback(self, callback: Callable):
        """添加警报回调"""
        self.alert_callbacks.append(callback)
    
    def get_realtime_data(self) -> Dict[str, Any]:
        """获取实时数据（用于GUI显示）"""
        data = {
            "timestamp": datetime.now().isoformat(),
            "metrics": {},
            "alerts": []
        }
        
        # 获取最新的指标值
        for name, collector in self.collectors.items():
            recent = collector.get_recent(10)  # 最近10秒
            if recent:
                latest = recent[-1]
                data["metrics"][name] = {
                    "value": latest.value,
                    "unit": latest.unit,
                    "timestamp": latest.timestamp.isoformat()
                }
        
        return data


# 全局实例
_performance_monitor = None


def get_performance_monitor() -> PerformanceMonitor:
    """获取全局性能监控器实例"""
    global _performance_monitor
    if _performance_monitor is None:
        _performance_monitor = PerformanceMonitor()
        _performance_monitor.start_monitoring()
    return _performance_monitor