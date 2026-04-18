"""
邮件通知模块
用于发送寄养结果通知邮件
"""

import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.header import Header
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


class EmailNotifier:
    """邮件通知器"""
    
    def __init__(self):
        # 发送方邮箱配置
        self.sender_email = "1933191436@qq.com"
        self.sender_password = "iakterxxyzvzjabc"  # QQ邮箱授权码
        self.smtp_server = "smtp.qq.com"
        self.smtp_port = 465  # SSL端口
        self.use_simple_format = True  # 使用简单格式避免编码问题
        
    def send_simple_notification(self, recipient_email, subject, content):
        """简单的文本邮件发送（备用方法）"""
        try:
            import email.utils
            
            # 创建简单文本邮件
            message = MIMEText(content)
            message['To'] = email.utils.formataddr(('', recipient_email))
            message['From'] = email.utils.formataddr(('阴阳师寄养助手', self.sender_email))
            message['Subject'] = subject
            
            # 使用SSL连接
            server = smtplib.SMTP_SSL(self.smtp_server, self.smtp_port)
            server.login(self.sender_email, self.sender_password)
            server.set_debuglevel(False)  # 关闭调试信息
            try:
                server.sendmail(self.sender_email, [recipient_email], msg=message.as_string())
            finally:
                server.quit()
            
            logger.info(f"简单邮件发送成功: {recipient_email}")
            return True
        except Exception as e:
            logger.error(f"简单邮件发送失败: {e}")
            return False
    
    def send_notification(self, recipient_email, subject, content, task_info=None):
        """
        发送通知邮件
        
        Args:
            recipient_email: 收件人邮箱
            subject: 邮件主题
            content: 邮件内容
            task_info: 任务信息字典，包含账号、服务器等信息
        
        Returns:
            bool: 发送成功返回True，失败返回False
        """
        try:
            import email.utils
            
            # 如果启用简单格式，直接使用简单文本邮件
            if self.use_simple_format:
                simple_content = content
                if task_info:
                    simple_content += f"\n\n任务信息:\n"
                    simple_content += f"账号ID: {task_info.get('id', '未知')}\n"
                    simple_content += f"服务器: {task_info.get('server', '未知')}\n"
                    simple_content += f"角色名: {task_info.get('name', '未知')}\n"
                    if 'result' in task_info:
                        simple_content += f"执行结果: {task_info.get('result')}\n"
                    if 'details' in task_info:
                        simple_content += f"\n{task_info.get('details')}\n"
                return self.send_simple_notification(recipient_email, subject, simple_content)
            
            # 创建HTML邮件对象
            msg = MIMEMultipart()
            msg['From'] = email.utils.formataddr(('阴阳师寄养助手', self.sender_email))
            msg['To'] = email.utils.formataddr(('', recipient_email))
            msg['Subject'] = subject
            
            # 构建邮件正文
            html_content = self._build_email_content(content, task_info)
            msg.attach(MIMEText(html_content, 'html', 'utf-8'))
            
            # 发送邮件
            server = smtplib.SMTP_SSL(self.smtp_server, self.smtp_port)
            server.login(self.sender_email, self.sender_password)
            server.set_debuglevel(False)
            try:
                server.sendmail(self.sender_email, [recipient_email], msg=msg.as_string())
            finally:
                server.quit()
                
            logger.info(f"邮件发送成功: {recipient_email}")
            return True
            
        except smtplib.SMTPAuthenticationError as e:
            logger.error(f"邮件认证失败，请检查邮箱和授权码: {e}")
            return False
        except smtplib.SMTPException as e:
            logger.error(f"SMTP错误: {e}")
            return False
        except Exception as e:
            logger.error(f"邮件发送失败: {type(e).__name__}: {e}")
            return False
    
    def _build_email_content(self, content, task_info=None):
        """构建邮件HTML内容"""
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        html = f"""
        <html>
        <head>
            <style>
                body {{
                    font-family: Arial, sans-serif;
                    line-height: 1.6;
                    color: #333;
                }}
                .container {{
                    max-width: 600px;
                    margin: 0 auto;
                    padding: 20px;
                    background-color: #f4f4f4;
                }}
                .header {{
                    background-color: #2c3e50;
                    color: white;
                    padding: 20px;
                    text-align: center;
                    border-radius: 5px 5px 0 0;
                }}
                .content {{
                    background-color: white;
                    padding: 20px;
                    border-radius: 0 0 5px 5px;
                    box-shadow: 0 2px 5px rgba(0,0,0,0.1);
                }}
                .info-table {{
                    width: 100%;
                    border-collapse: collapse;
                    margin: 20px 0;
                }}
                .info-table td {{
                    padding: 10px;
                    border-bottom: 1px solid #ddd;
                }}
                .info-table td:first-child {{
                    font-weight: bold;
                    width: 30%;
                    color: #2c3e50;
                }}
                .success {{
                    color: #27ae60;
                    font-weight: bold;
                }}
                .failure {{
                    color: #e74c3c;
                    font-weight: bold;
                }}
                .footer {{
                    text-align: center;
                    margin-top: 20px;
                    color: #7f8c8d;
                    font-size: 12px;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>阴阳师寄养通知</h2>
                </div>
                <div class="content">
                    <h3>{content}</h3>
        """
        
        if task_info:
            html += """
                    <table class="info-table">
            """
            
            # 添加任务信息
            if 'id' in task_info:
                html += f"""
                        <tr>
                            <td>账号ID</td>
                            <td>{task_info['id']}</td>
                        </tr>
                """
            
            if 'server' in task_info:
                html += f"""
                        <tr>
                            <td>服务器</td>
                            <td>{task_info['server']}</td>
                        </tr>
                """
            
            if 'name' in task_info:
                html += f"""
                        <tr>
                            <td>角色名</td>
                            <td>{task_info['name']}</td>
                        </tr>
                """
            
            if 'mode' in task_info:
                html += f"""
                        <tr>
                            <td>寄养模式</td>
                            <td>{task_info['mode']}</td>
                        </tr>
                """
            
            if 'result' in task_info:
                result_class = 'success' if task_info['result'] == '成功' else 'failure'
                html += f"""
                        <tr>
                            <td>执行结果</td>
                            <td class="{result_class}">{task_info['result']}</td>
                        </tr>
                """
            
            if 'details' in task_info:
                html += f"""
                        <tr>
                            <td>详细信息</td>
                            <td>{task_info['details']}</td>
                        </tr>
                """
            
            html += """
                    </table>
            """
        
        html += f"""
                    <div class="footer">
                        <p>发送时间: {current_time}</p>
                        <p>此邮件由阴阳师寄养助手自动发送，请勿回复</p>
                    </div>
                </div>
            </div>
        </body>
        </html>
        """
        
        return html
    
    def send_jiyang_result(self, recipient_email, ji, result_code, notify_failure=True):
        """
        发送寄养结果通知
        
        Args:
            recipient_email: 收件人邮箱
            ji: 寄养任务对象
            result_code: 结果代码 (0=成功, 1=失败, 2=被挤号, 20=已寄养, 3000=卡住)
            notify_failure: 是否通知失败
        """
        # 解析结果
        if result_code == 0:
            result = "成功"
            subject = "寄养成功通知"
            content = "您的寄养任务已成功完成！"
            should_notify = False  # 成功不通知
        elif result_code == 20:
            result = "已寄养"
            subject = "寄养状态通知"
            content = "检测到该账号已经完成寄养。"
            should_notify = False  # 已寄养也不通知
        elif result_code == 2:
            result = "被挤号"
            subject = "寄养失败通知 - 被挤号"
            content = "寄养失败：账号在其他设备登录。"
            should_notify = notify_failure
        elif result_code == 3000:
            result = "卡住"
            subject = "寄养失败通知 - 程序卡住"
            content = "寄养失败：程序执行过程中卡住。"
            should_notify = notify_failure
        else:
            result = "失败"
            subject = "寄养失败通知"
            content = "寄养任务执行失败。"
            should_notify = notify_failure
        
        # 判断是否需要发送通知
        if not should_notify:
            return
        
        # 构建任务信息
        task_info = {
            'id': getattr(ji, 'id', '未知'),
            'server': getattr(ji, 'server', '未知'),
            'name': getattr(ji, 'name', '未知'),
            'mode': getattr(ji, 'mode', '默认'),
            'result': result,
            'details': self._get_result_details(result_code)
        }
        
        # 发送邮件
        self.send_notification(recipient_email, subject, content, task_info)
    
    def _get_result_details(self, result_code):
        """获取结果详情描述"""
        details_map = {
            0: "寄养任务已成功完成，式神已安置到指定位置。",
            1: "未能找到合适的寄养位置或寄养过程中出现错误。",
            2: "账号在其他设备登录，当前设备被强制下线。",
            20: "该账号今日已完成寄养，无需重复操作。",
            3000: "程序在执行过程中响应超时或卡住，请检查游戏状态。"
        }
        return details_map.get(result_code, "未知错误，请查看日志了解详情。")


# 单例模式
email_notifier = EmailNotifier()


def send_jiyang_notification(recipient_email, ji, result_code, config):
    """
    便捷函数：发送寄养通知
    
    Args:
        recipient_email: 收件人邮箱
        ji: 寄养任务对象
        result_code: 结果代码
        config: 配置字典，包含 notify_failure
    """
    if not recipient_email or recipient_email.strip() == '':
        return
    
    notify_failure = config.get('notify_failure', True)
    
    email_notifier.send_jiyang_result(
        recipient_email, 
        ji, 
        result_code,
        notify_failure
    )