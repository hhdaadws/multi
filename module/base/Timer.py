from datetime import datetime

class Timer:
    def __init__(self, year, month, day, hour, minute):
        # 保存设定的时间
        self.target_time = datetime(year, month, day, hour, minute)

    def is_time_exceeded(self):
        # 获取当前系统时间
        current_time = datetime.now()
        # 判断当前时间是否超过设定的时间
        return current_time > self.target_time

