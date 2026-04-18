"""
图片识别配置管理界面
"""

import sys
import json
import os
from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *


class ImageRecognitionConfigDialog(QDialog):
    """图片识别配置对话框"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.config_path = "C:/data/config/image_recognition_config.json"
        self.config = self.load_config()
        self.init_ui()
    
    def init_ui(self):
        self.setWindowTitle("图片识别配置管理")
        self.setModal(True)
        self.resize(900, 600)
        
        # 设置样式
        self.setStyleSheet("""
            QTableWidget {
                border: 1px solid #ddd;
                border-radius: 5px;
                background-color: white;
            }
            QTableWidget::item {
                padding: 5px;
            }
            QPushButton {
                border: 1px solid #2980b9;
                border-radius: 3px;
                padding: 3px 8px;
                background-color: #3498db;
                color: white;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #2980b9;
            }
            QPushButton:pressed {
                background-color: #21618c;
            }
            QPushButton#delete_button {
                background-color: #e74c3c;
                border: 1px solid #c0392b;
            }
            QPushButton#delete_button:hover {
                background-color: #c0392b;
            }
            QGroupBox {
                font-weight: bold;
                border: 1px solid #ddd;
                border-radius: 5px;
                margin-top: 10px;
                padding-top: 10px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px 0 5px;
            }
        """)
        
        layout = QVBoxLayout()
        
        # 工具栏
        toolbar_layout = QHBoxLayout()
        
        add_button = QPushButton("添加任务")
        add_button.clicked.connect(self.add_task)
        toolbar_layout.addWidget(add_button)
        
        reload_button = QPushButton("重新加载")
        reload_button.clicked.connect(self.reload_config)
        toolbar_layout.addWidget(reload_button)
        
        save_button = QPushButton("保存配置")
        save_button.clicked.connect(self.save_config)
        toolbar_layout.addWidget(save_button)
        
        toolbar_layout.addStretch()
        layout.addLayout(toolbar_layout)
        
        # 任务列表
        self.task_table = QTableWidget()
        self.task_table.setColumnCount(7)
        self.task_table.setHorizontalHeaderLabels([
            "名称", "描述", "启用", "图片路径", "阈值", "动作", "操作"
        ])
        # 设置列宽
        self.task_table.setColumnWidth(0, 100)  # 名称
        self.task_table.setColumnWidth(1, 120)  # 描述
        self.task_table.setColumnWidth(2, 50)   # 启用
        self.task_table.setColumnWidth(3, 200)  # 图片路径
        self.task_table.setColumnWidth(4, 60)   # 阈值
        self.task_table.setColumnWidth(5, 80)   # 动作
        self.task_table.setColumnWidth(6, 180)  # 操作 - 增加宽度
        self.task_table.horizontalHeader().setStretchLastSection(False)
        layout.addWidget(self.task_table)
        
        # 全局设置
        settings_group = QGroupBox("全局设置")
        settings_layout = QFormLayout()
        
        self.interval_input = QDoubleSpinBox()
        self.interval_input.setRange(0.1, 10.0)
        self.interval_input.setSingleStep(0.5)
        self.interval_input.setValue(self.config.get('global_settings', {}).get('check_interval', 2.0))
        settings_layout.addRow("检查间隔(秒):", self.interval_input)
        
        self.logging_check = QCheckBox()
        self.logging_check.setChecked(self.config.get('global_settings', {}).get('enable_logging', True))
        settings_layout.addRow("启用日志:", self.logging_check)
        
        settings_group.setLayout(settings_layout)
        layout.addWidget(settings_group)
        
        self.setLayout(layout)
        self.refresh_table()
    
    def load_config(self):
        """加载配置"""
        try:
            if os.path.exists(self.config_path):
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            QMessageBox.warning(self, "警告", f"加载配置失败: {e}")
        
        # 返回默认配置
        return {
            "recognition_tasks": [],
            "global_settings": {
                "check_interval": 2.0,
                "enable_logging": True,
                "screenshot_method": "default"
            }
        }
    
    def save_config(self):
        """保存配置"""
        try:
            # 更新全局设置
            self.config['global_settings']['check_interval'] = self.interval_input.value()
            self.config['global_settings']['enable_logging'] = self.logging_check.isChecked()
            
            # 保存到文件
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, ensure_ascii=False, indent=4)
            
            QMessageBox.information(self, "成功", "配置已保存")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存配置失败: {e}")
    
    def refresh_table(self):
        """刷新任务表格"""
        tasks = self.config.get('recognition_tasks', [])
        self.task_table.setRowCount(len(tasks))
        
        # 设置默认行高
        self.task_table.verticalHeader().setDefaultSectionSize(40)  # 增加到40像素
        
        for row, task in enumerate(tasks):
            # 名称
            self.task_table.setItem(row, 0, QTableWidgetItem(task.get('name', '')))
            
            # 描述
            self.task_table.setItem(row, 1, QTableWidgetItem(task.get('description', '')))
            
            # 启用
            enabled_check = QCheckBox()
            enabled_check.setChecked(task.get('enabled', True))
            enabled_check.stateChanged.connect(lambda state, r=row: self.update_task_enabled(r, state))
            self.task_table.setCellWidget(row, 2, enabled_check)
            
            # 图片路径
            path_widget = QWidget()
            path_layout = QHBoxLayout()
            path_layout.setContentsMargins(5, 2, 5, 2)
            path_layout.setSpacing(5)
            
            path_label = QLabel(task.get('image_path', ''))
            path_label.setMaximumWidth(160)
            path_label.setToolTip(task.get('image_path', ''))  # 显示完整路径作为提示
            path_layout.addWidget(path_label)
            
            browse_button = QPushButton("浏览")
            browse_button.setFixedSize(50, 25)
            browse_button.clicked.connect(lambda _, r=row: self.browse_image(r))
            path_layout.addWidget(browse_button)
            
            path_widget.setLayout(path_layout)
            self.task_table.setCellWidget(row, 3, path_widget)
            
            # 阈值
            threshold_spin = QDoubleSpinBox()
            threshold_spin.setRange(0.1, 1.0)
            threshold_spin.setSingleStep(0.05)
            threshold_spin.setValue(task.get('threshold', 0.8))
            threshold_spin.valueChanged.connect(lambda value, r=row: self.update_task_threshold(r, value))
            self.task_table.setCellWidget(row, 4, threshold_spin)
            
            # 动作
            action_combo = QComboBox()
            action_combo.addItems(["click", "none"])
            action_combo.setCurrentText(task.get('action', 'click'))
            action_combo.currentTextChanged.connect(lambda text, r=row: self.update_task_action(r, text))
            self.task_table.setCellWidget(row, 5, action_combo)
            
            # 操作按钮
            operation_widget = QWidget()
            operation_layout = QHBoxLayout()
            operation_layout.setContentsMargins(5, 2, 5, 2)
            operation_layout.setSpacing(5)
            
            edit_button = QPushButton("编辑")
            edit_button.setFixedSize(65, 28)  # 统一尺寸
            edit_button.clicked.connect(lambda _, r=row: self.edit_task(r))
            operation_layout.addWidget(edit_button)
            
            delete_button = QPushButton("删除")
            delete_button.setObjectName("delete_button")
            delete_button.setFixedSize(65, 28)  # 稍微增加尺寸
            delete_button.clicked.connect(lambda _, r=row: self.delete_task(r))
            operation_layout.addWidget(delete_button)
            
            operation_widget.setLayout(operation_layout)
            self.task_table.setCellWidget(row, 6, operation_widget)
    
    def add_task(self):
        """添加新任务"""
        dialog = TaskEditDialog(self)
        if dialog.exec_():
            task = dialog.get_task()
            self.config['recognition_tasks'].append(task)
            self.refresh_table()
    
    def edit_task(self, row):
        """编辑任务"""
        task = self.config['recognition_tasks'][row]
        dialog = TaskEditDialog(self, task)
        if dialog.exec_():
            self.config['recognition_tasks'][row] = dialog.get_task()
            self.refresh_table()
    
    def delete_task(self, row):
        """删除任务"""
        reply = QMessageBox.question(self, "确认", "确定要删除这个任务吗？")
        if reply == QMessageBox.Yes:
            del self.config['recognition_tasks'][row]
            self.refresh_table()
    
    def browse_image(self, row):
        """浏览图片"""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择图片", "C:/data/config/images", 
            "图片文件 (*.png *.jpg *.jpeg *.bmp)"
        )
        if file_path:
            self.config['recognition_tasks'][row]['image_path'] = file_path
            self.refresh_table()
    
    def update_task_enabled(self, row, state):
        """更新任务启用状态"""
        self.config['recognition_tasks'][row]['enabled'] = (state == Qt.Checked)
    
    def update_task_threshold(self, row, value):
        """更新任务阈值"""
        self.config['recognition_tasks'][row]['threshold'] = value
    
    def update_task_action(self, row, action):
        """更新任务动作"""
        self.config['recognition_tasks'][row]['action'] = action
    
    def reload_config(self):
        """重新加载配置"""
        self.config = self.load_config()
        self.refresh_table()
        QMessageBox.information(self, "成功", "配置已重新加载")


class TaskEditDialog(QDialog):
    """任务编辑对话框"""
    
    def __init__(self, parent=None, task=None):
        super().__init__(parent)
        self.task = task or self.create_default_task()
        self.init_ui()
    
    def create_default_task(self):
        """创建默认任务"""
        return {
            "name": "new_task",
            "description": "新任务",
            "enabled": True,
            "image_path": "",
            "threshold": 0.8,
            "action": "click",
            "click_target": "image",
            "click_offset": {"x": 0, "y": 0},
            "custom_region": None,
            "wait_after_click": 1.0,
            "max_retries": 1
        }
    
    def init_ui(self):
        self.setWindowTitle("编辑任务")
        self.setModal(True)
        self.resize(400, 500)
        
        layout = QFormLayout()
        
        # 基本信息
        self.name_input = QLineEdit(self.task.get('name', ''))
        layout.addRow("任务名称:", self.name_input)
        
        self.desc_input = QLineEdit(self.task.get('description', ''))
        layout.addRow("任务描述:", self.desc_input)
        
        # 点击目标
        self.click_target_combo = QComboBox()
        self.click_target_combo.addItems(["image", "custom", "none"])
        self.click_target_combo.setCurrentText(self.task.get('click_target', 'image'))
        layout.addRow("点击目标:", self.click_target_combo)
        
        # 点击偏移
        offset_widget = QWidget()
        offset_layout = QHBoxLayout()
        offset_layout.setContentsMargins(0, 0, 0, 0)
        
        self.offset_x = QSpinBox()
        self.offset_x.setRange(-500, 500)
        self.offset_x.setValue(self.task.get('click_offset', {}).get('x', 0))
        offset_layout.addWidget(QLabel("X:"))
        offset_layout.addWidget(self.offset_x)
        
        self.offset_y = QSpinBox()
        self.offset_y.setRange(-500, 500)
        self.offset_y.setValue(self.task.get('click_offset', {}).get('y', 0))
        offset_layout.addWidget(QLabel("Y:"))
        offset_layout.addWidget(self.offset_y)
        
        offset_widget.setLayout(offset_layout)
        layout.addRow("点击偏移:", offset_widget)
        
        # 等待时间
        self.wait_input = QDoubleSpinBox()
        self.wait_input.setRange(0, 10.0)
        self.wait_input.setSingleStep(0.5)
        self.wait_input.setValue(self.task.get('wait_after_click', 1.0))
        layout.addRow("点击后等待(秒):", self.wait_input)
        
        # 重试次数
        self.retry_input = QSpinBox()
        self.retry_input.setRange(1, 10)
        self.retry_input.setValue(self.task.get('max_retries', 1))
        layout.addRow("最大重试次数:", self.retry_input)
        
        # 按钮
        button_layout = QHBoxLayout()
        
        ok_button = QPushButton("确定")
        ok_button.clicked.connect(self.accept)
        button_layout.addWidget(ok_button)
        
        cancel_button = QPushButton("取消")
        cancel_button.clicked.connect(self.reject)
        button_layout.addWidget(cancel_button)
        
        layout.addRow(button_layout)
        
        self.setLayout(layout)
    
    def get_task(self):
        """获取编辑后的任务"""
        self.task['name'] = self.name_input.text()
        self.task['description'] = self.desc_input.text()
        self.task['click_target'] = self.click_target_combo.currentText()
        self.task['click_offset'] = {
            'x': self.offset_x.value(),
            'y': self.offset_y.value()
        }
        self.task['wait_after_click'] = self.wait_input.value()
        self.task['max_retries'] = self.retry_input.value()
        return self.task


if __name__ == "__main__":
    app = QApplication(sys.argv)
    dialog = ImageRecognitionConfigDialog()
    dialog.show()
    sys.exit(app.exec_())