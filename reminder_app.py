#!/usr/bin/env python3
"""
图片批量预览工具 v9.0 - 新增筛选、流畅滚动和图片旋转功能
新增功能：
1. 添加文件类型筛选功能
2. 优化滚动流畅性，减少割裂感
3. 添加图片旋转功能，可回正竖拍图片
4. 修复之前版本的问题
"""

import os
import sys
import threading
import time
from pathlib import Path
from PIL import Image, ImageFile, ImageTk, ImageOps
import rawpy
import numpy as np
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import traceback
from collections import OrderedDict
import queue
import shutil
import imagehash
from itertools import combinations
import hashlib

# GUI库
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.font import Font
from tkinter import simpledialog

# 启用大图片支持
ImageFile.LOAD_TRUNCATED_IMAGES = True
Image.MAX_IMAGE_PIXELS = None


class ImageLoader:
    """图片加载器类 - 多级缓存和异步加载"""

    def __init__(self, max_cache_size=20):
        self.image_cache = OrderedDict()  # 使用OrderedDict实现LRU缓存
        self.thumbnail_cache = OrderedDict()  # 缩略图缓存
        self.max_cache_size = max_cache_size
        self.loading_queue = queue.Queue()  # 加载队列
        self.loading_threads = []
        self.stop_loading = False

        # 启动加载线程
        self.start_loader_threads(4)  # 4个加载线程

    def start_loader_threads(self, num_threads):
        """启动图片加载线程"""
        for i in range(num_threads):
            thread = threading.Thread(target=self._loader_worker, daemon=True)
            thread.start()
            self.loading_threads.append(thread)

    def _loader_worker(self):
        """加载器工作线程"""
        while not self.stop_loading:
            try:
                task = self.loading_queue.get(timeout=0.1)
                if task is None:
                    break

                func, args, callback = task
                try:
                    result = func(*args)
                    if callback:
                        callback(result)
                except Exception as e:
                    print(f"加载器错误: {e}")
                finally:
                    self.loading_queue.task_done()

            except queue.Empty:
                continue
            except Exception as e:
                print(f"加载器线程错误: {e}")

    def queue_load_task(self, func, args, callback=None):
        """添加加载任务到队列"""
        self.loading_queue.put((func, args, callback))

    def load_image(self, image_path, use_half_size=True, target_size=None, is_thumbnail=False, rotate_angle=0):
        """加载图片 - 优化RAW格式亮度，支持旋转"""
        cache_key = (str(image_path), use_half_size, target_size, is_thumbnail, rotate_angle)

        # 检查缓存
        if cache_key in self.image_cache:
            # 更新LRU顺序
            self.image_cache.move_to_end(cache_key)
            return self.image_cache[cache_key]

        try:
            # 获取文件扩展名
            ext = image_path.suffix.lower()

            # 根据文件类型选择加载方式
            if ext in {'.cr2', '.cr3', '.nef', '.arw', '.dng', '.raw', '.raf', '.orf', '.pef', '.sr2'}:
                # RAW格式文件 - 优化亮度参数
                with rawpy.imread(str(image_path)) as raw:
                    # 使用优化的处理参数，获得更好的亮度表现
                    rgb = raw.postprocess(
                        use_camera_wb=True,  # 使用相机白平衡
                        half_size=use_half_size,
                        output_bps=8,
                        output_color=rawpy.ColorSpace.sRGB,
                        gamma=(2.2, 12.92),  # 使用更柔和的gamma曲线
                        no_auto_bright=False,  # 启用自动亮度调整
                        user_wb=None,
                        auto_bright_thr=0.01,  # 自动亮度调整阈值
                        bright=1.2,  # 适当提高亮度
                        highlight_mode=2,  # 线性高光模式
                        exp_shift=1.0,  # 曝光补偿
                        exp_preserve_highlights=0.8,  # 保护高光
                        no_auto_scale=False,  # 允许自动缩放
                        median_filter_passes=0,
                        use_auto_wb=False,
                        four_color_rgb=False
                    )

                    img = Image.fromarray(rgb)
            else:
                # 普通图片格式 - 直接加载
                try:
                    img = Image.open(image_path)
                    # 检查图片方向信息（EXIF）
                    try:
                        exif = img._getexif()
                        if exif is not None:
                            orientation = exif.get(0x0112)  # EXIF orientation tag
                            if orientation is not None:
                                # 根据方向信息自动旋转
                                if orientation == 3:
                                    img = img.rotate(180, expand=True)
                                elif orientation == 6:
                                    img = img.rotate(270, expand=True)
                                elif orientation == 8:
                                    img = img.rotate(90, expand=True)
                    except Exception as e:
                        print(f"读取EXIF信息失败: {e}")

                    if img.mode in ('RGBA', 'LA', 'P'):
                        img = img.convert('RGB')
                except Exception as e:
                    print(f"无法用PIL打开 {image_path}: {e}")
                    # 尝试用rawpy作为后备（某些特殊格式）
                    try:
                        with rawpy.imread(str(image_path)) as raw:
                            rgb = raw.postprocess(
                                use_camera_wb=True,
                                half_size=True,
                                output_bps=8,
                                output_color=rawpy.ColorSpace.sRGB,
                                bright=1.2  # 提高亮度
                            )
                            img = Image.fromarray(rgb)
                    except:
                        raise e

            # 应用旋转
            if rotate_angle != 0:
                img = img.rotate(rotate_angle, expand=True, resample=Image.Resampling.BICUBIC)

            # 调整大小
            if target_size:
                img.thumbnail(target_size, Image.Resampling.LANCZOS)

            # 存入缓存
            self.image_cache[cache_key] = img

            # 限制缓存大小
            if len(self.image_cache) > self.max_cache_size:
                self.image_cache.popitem(last=False)

            return img

        except Exception as e:
            print(f"加载图片失败 {image_path}: {e}")
            # 返回错误图片
            error_img = Image.new('RGB', (800, 600), color='#333333')
            return error_img

    def preload_images(self, image_paths, indices, use_half_size=True, target_size=None):
        """预加载指定索引的图片"""
        for idx in indices:
            if 0 <= idx < len(image_paths):
                image_path = image_paths[idx]
                # 异步加载
                self.queue_load_task(
                    self.load_image,
                    (image_path, use_half_size, target_size),
                    None  # 不需要回调，只是填充缓存
                )

    def clear_cache(self):
        """清空缓存"""
        self.image_cache.clear()
        self.thumbnail_cache.clear()

    def shutdown(self):
        """关闭加载器"""
        self.stop_loading = True
        for _ in range(len(self.loading_threads)):
            self.loading_queue.put(None)

        for thread in self.loading_threads:
            thread.join(timeout=1.0)


class ImageViewerWindow:
    """图片查看器窗口类 - 新增旋转功能"""

    def __init__(self, parent, image_paths, current_index, update_callback):
        """
        初始化图片查看器窗口

        Args:
            parent: 父窗口
            image_paths: 图片路径列表
            current_index: 当前图片索引
            update_callback: 更新回调函数（删除图片后调用）
        """
        self.parent = parent
        self.image_paths = image_paths
        self.current_index = current_index
        self.update_callback = update_callback

        # 存储当前打开的图片路径，用于检查文件占用
        self.current_image_path = image_paths[current_index] if image_paths else None

        # 存储当前文件夹的"暂定"文件夹路径
        self.current_pending_folder = None

        # 图片加载器
        self.image_loader = ImageLoader(max_cache_size=10)

        # 预加载相关
        self.preload_range = 2  # 预加载前后2张图片
        self.pending_loads = set()  # 正在加载的图片
        self.loaded_images = {}  # 已加载的图片缓存

        # 旋转相关
        self.current_rotate_angle = 0  # 当前旋转角度
        self.original_image = None  # 原始图片
        self.rotated_image = None  # 旋转后的图片
        self.image_modified = False  # 图片是否被修改（旋转）

        # 创建窗口
        self.window = tk.Toplevel(parent.root)
        self.window.title(f"图片查看器 ({current_index + 1}/{len(image_paths)})")
        self.window.geometry("1200x800")

        # 窗口居中显示
        self.center_window()

        # 图片缩放相关变量
        self.zoom_level = 1.0
        self.min_zoom = 0.1
        self.max_zoom = 10.0
        self.zoom_step = 0.1
        self.current_photo = None

        # 鼠标状态
        self.pan_start_x = 0
        self.pan_start_y = 0
        self.is_panning = False

        # 加载状态
        self.is_loading = False
        self.loading_start_time = 0

        # 创建UI
        self.create_widgets()

        # 绑定键盘事件
        self.bind_events()

        # 加载并显示当前图片
        self.load_current_image()

        # 预加载相邻图片
        self.preload_neighbor_images()

        # 窗口关闭事件
        self.window.protocol("WM_DELETE_WINDOW", self.on_closing)

        # 立即获得焦点
        self.window.focus_set()
        self.canvas.focus_set()

    def center_window(self):
        """使窗口居中显示"""
        self.window.update_idletasks()
        width = self.window.winfo_width()
        height = self.window.winfo_height()
        x = (self.window.winfo_screenwidth() // 2) - (width // 2)
        y = (self.window.winfo_screenheight() // 2) - (height // 2)
        self.window.geometry(f'{width}x{height}+{x}+{y}')

    def create_widgets(self):
        """创建UI组件"""
        # 主容器
        main_container = ttk.Frame(self.window)
        main_container.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # 顶部工具栏
        toolbar = ttk.Frame(main_container)
        toolbar.pack(fill=tk.X, pady=(0, 10))

        # 导航按钮
        nav_frame = ttk.Frame(toolbar)
        nav_frame.pack(side=tk.LEFT)

        self.prev_btn = ttk.Button(nav_frame, text="◀ 上一张",
                                   command=self.show_previous_image, width=12)
        self.prev_btn.pack(side=tk.LEFT, padx=(0, 5))

        self.next_btn = ttk.Button(nav_frame, text="下一张 ▶",
                                   command=self.show_next_image, width=12)
        self.next_btn.pack(side=tk.LEFT, padx=5)

        # 缩放控制
        zoom_frame = ttk.Frame(toolbar)
        zoom_frame.pack(side=tk.LEFT, padx=20)

        ttk.Label(zoom_frame, text="缩放:").pack(side=tk.LEFT, padx=(0, 5))

        self.zoom_out_btn = ttk.Button(zoom_frame, text="➖",
                                       command=self.zoom_out, width=3)
        self.zoom_out_btn.pack(side=tk.LEFT, padx=(0, 5))

        self.zoom_in_btn = ttk.Button(zoom_frame, text="➕",
                                      command=self.zoom_in, width=3)
        self.zoom_in_btn.pack(side=tk.LEFT, padx=(0, 5))

        self.reset_zoom_btn = ttk.Button(zoom_frame, text="重置",
                                         command=self.reset_zoom, width=8)
        self.reset_zoom_btn.pack(side=tk.LEFT)

        # 旋转控制
        rotate_frame = ttk.Frame(toolbar)
        rotate_frame.pack(side=tk.LEFT, padx=20)

        ttk.Label(rotate_frame, text="旋转:").pack(side=tk.LEFT, padx=(0, 5))

        self.rotate_left_btn = ttk.Button(rotate_frame, text="↶ 左转90°",
                                          command=lambda: self.rotate_image(-90), width=10)
        self.rotate_left_btn.pack(side=tk.LEFT, padx=(0, 5))

        self.rotate_right_btn = ttk.Button(rotate_frame, text="↷ 右转90°",
                                           command=lambda: self.rotate_image(90), width=10)
        self.rotate_right_btn.pack(side=tk.LEFT, padx=(0, 5))

        self.save_rotation_btn = ttk.Button(rotate_frame, text="💾 保存旋转",
                                            command=self.save_rotation, width=10, state=tk.DISABLED)
        self.save_rotation_btn.pack(side=tk.LEFT)

        # 快速预览模式
        self.fast_mode_btn = ttk.Button(toolbar, text="⚡ 快速模式",
                                        command=self.toggle_fast_mode, width=12)
        self.fast_mode_btn.pack(side=tk.LEFT, padx=20)

        # 移动到暂定文件夹按钮
        self.move_to_pending_btn = ttk.Button(toolbar, text="📂 移到暂定",
                                              command=self.move_to_pending_folder, width=12)
        self.move_to_pending_btn.pack(side=tk.RIGHT, padx=(0, 5))

        # 关闭按钮
        self.close_btn = ttk.Button(toolbar, text="关闭",
                                    command=self.window.destroy, width=10)
        self.close_btn.pack(side=tk.RIGHT)

        # 图片显示区域
        display_frame = ttk.Frame(main_container)
        display_frame.pack(fill=tk.BOTH, expand=True)

        # 创建Canvas和滚动条
        self.canvas = tk.Canvas(display_frame, bg='black', highlightthickness=0)

        # 水平和垂直滚动条
        self.v_scrollbar = ttk.Scrollbar(display_frame, orient=tk.VERTICAL,
                                         command=self.canvas.yview)
        self.h_scrollbar = ttk.Scrollbar(display_frame, orient=tk.HORIZONTAL,
                                         command=self.canvas.xview)

        self.canvas.configure(yscrollcommand=self.v_scrollbar.set,
                              xscrollcommand=self.h_scrollbar.set)

        # 加载中提示
        self.loading_label = tk.Label(self.canvas, text="加载中...",
                                      font=('Arial', 14), bg='black', fg='white')

        # 在Canvas中创建图像容器
        self.image_container = self.canvas.create_rectangle(0, 0, 0, 0, fill='black')

        # 使用grid布局替代pack
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.v_scrollbar.grid(row=0, column=1, sticky="ns")
        self.h_scrollbar.grid(row=1, column=0, sticky="ew")

        display_frame.grid_rowconfigure(0, weight=1)
        display_frame.grid_columnconfigure(0, weight=1)

        # 底部信息栏
        info_frame = ttk.Frame(main_container)
        info_frame.pack(fill=tk.X, pady=(10, 0))

        # 文件信息
        self.info_label = ttk.Label(info_frame, text="")
        self.info_label.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # 旋转和缩放信息
        self.status_label = ttk.Label(info_frame, text="")
        self.status_label.pack(side=tk.RIGHT, padx=(0, 10))

        # 加载时间信息
        self.load_time_label = ttk.Label(info_frame, text="", font=('Arial', 9))
        self.load_time_label.pack(side=tk.RIGHT, padx=20)

        # 提示信息
        hint_label = ttk.Label(info_frame,
                               text="提示: 左右键切换图片 | 滚轮缩放 | R/L旋转图片 | S保存旋转 | Del移到暂定文件夹 | ESC关闭",
                               font=('Arial', 9))
        hint_label.pack(side=tk.RIGHT, padx=20)

    def bind_events(self):
        """绑定事件"""
        # 键盘事件
        self.window.bind("<Key>", self.on_key_press)

        # 鼠标滚轮事件
        self.canvas.bind("<MouseWheel>", self.on_mousewheel)  # Windows
        self.canvas.bind("<Button-4>", self.on_mousewheel_linux)  # Linux向上滚动
        self.canvas.bind("<Button-5>", self.on_mousewheel_linux)  # Linux向下滚动

        # 鼠标拖拽事件（用于平移图片）
        self.canvas.bind("<ButtonPress-1>", self.start_pan)
        self.canvas.bind("<B1-Motion>", self.pan_image)
        self.canvas.bind("<ButtonRelease-1>", self.stop_pan)

        # 双击事件
        self.canvas.bind("<Double-Button-1>", self.reset_zoom_and_position)

    def show_loading_indicator(self, show=True):
        """显示/隐藏加载指示器"""
        if show:
            self.canvas.delete("image")  # 移除当前图片
            # 居中显示加载提示
            canvas_width = self.canvas.winfo_width()
            canvas_height = self.canvas.winfo_height()

            if canvas_width > 1 and canvas_height > 1:
                x = canvas_width // 2
                y = canvas_height // 2
                self.canvas.create_text(x, y, text="加载中...",
                                        font=('Arial', 14), fill='white', tags="loading")
        else:
            self.canvas.delete("loading")

    def preload_neighbor_images(self):
        """预加载相邻图片"""
        if not self.image_paths:
            return

        preload_indices = []

        # 预加载前2张和后2张
        for offset in range(-self.preload_range, self.preload_range + 1):
            if offset == 0:
                continue  # 跳过当前图片

            idx = self.current_index + offset
            if 0 <= idx < len(self.image_paths):
                preload_indices.append(idx)

        # 异步预加载
        self.image_loader.preload_images(
            self.image_paths,
            preload_indices,
            use_half_size=True,  # 预加载使用半尺寸
            target_size=(1200, 800)  # 目标尺寸
        )

    def load_current_image(self, use_fast_mode=True):
        """加载当前图片 - 优化版"""
        if not self.image_paths or self.is_loading:
            return

        image_path = self.image_paths[self.current_index]
        self.current_image_path = image_path  # 更新当前图片路径

        # 显示加载中提示
        self.show_loading_indicator(True)
        self.is_loading = True
        self.loading_start_time = time.time()

        # 更新窗口标题
        self.window.title(f"图片查看器 - {image_path.name} ({self.current_index + 1}/{len(self.image_paths)})")

        # 更新按钮状态
        self.prev_btn.config(state=tk.NORMAL if self.current_index > 0 else tk.DISABLED)
        self.next_btn.config(state=tk.NORMAL if self.current_index < len(self.image_paths) - 1 else tk.DISABLED)

        # 异步加载图片
        self.image_loader.queue_load_task(
            self._load_image_task,
            (image_path, use_fast_mode, self.current_rotate_angle),
            self._on_image_loaded
        )

    def _load_image_task(self, image_path, use_fast_mode, rotate_angle):
        """图片加载任务"""
        # 确定加载模式
        if use_fast_mode:
            # 快速模式：加载半尺寸
            use_half_size = True
            target_size = (1200, 800)  # 限制尺寸
        else:
            # 高质量模式：加载全尺寸
            use_half_size = False
            target_size = None

        # 加载图片（带旋转）
        img = self.image_loader.load_image(image_path, use_half_size, target_size, rotate_angle=rotate_angle)

        return image_path, img

    def _on_image_loaded(self, result):
        """图片加载完成回调"""
        if not result:
            return

        image_path, img = result

        # 检查是否还是当前图片
        if not (0 <= self.current_index < len(self.image_paths)):
            return

        if image_path != self.image_paths[self.current_index]:
            return  # 用户已经切换图片

        # 在主线程中更新UI
        self.window.after(0, self._update_image_display, img, image_path)

    def _update_image_display(self, img, image_path):
        """更新图片显示"""
        try:
            # 保存原始图片
            self.original_image = img.copy() if hasattr(img, 'copy') else img

            # 重置缩放
            self.zoom_level = 1.0

            # 计算显示大小
            self.display_size = img.size

            # 转换为PhotoImage
            self.current_photo = ImageTk.PhotoImage(img)

            # 隐藏加载提示
            self.show_loading_indicator(False)

            # 在Canvas中显示图片
            self.canvas.delete("image")
            self.image_id = self.canvas.create_image(
                self.display_size[0] // 2,
                self.display_size[1] // 2,
                image=self.current_photo,
                tags="image"
            )

            # 更新Canvas大小和滚动区域
            self.canvas.config(
                width=min(self.display_size[0], 1200),
                height=min(self.display_size[1], 800),
                scrollregion=(0, 0, self.display_size[0], self.display_size[1])
            )

            # 更新信息
            self.update_info_label(image_path)
            self.update_status_label()

            # 计算加载时间
            load_time = time.time() - self.loading_start_time
            self.load_time_label.config(text=f"加载: {load_time:.2f}s")

            # 居中显示图片
            self.center_image()

            # 加载完成
            self.is_loading = False

        except Exception as e:
            print(f"更新图片显示失败: {e}")
            self.show_loading_indicator(False)
            self.is_loading = False

    def update_info_label(self, image_path):
        """更新信息标签"""
        try:
            stat = image_path.stat()
            size = self.format_size(stat.st_size)
            mtime = datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')

            # 获取图片信息
            if self.original_image:
                width, height = self.original_image.size
                mode = "快速" if self.original_image.width <= 1200 else "高质量"
                info_text = f"{image_path.name} | {mode}模式 | 尺寸: {width}×{height} | 大小: {size}"
            else:
                info_text = f"{image_path.name} | 大小: {size}"

            self.info_label.config(text=info_text)
        except:
            self.info_label.config(text=str(image_path))

    def update_status_label(self):
        """更新状态标签"""
        zoom_percent = int(self.zoom_level * 100)
        rotate_text = f"旋转: {self.current_rotate_angle}° " if self.current_rotate_angle != 0 else ""
        status_text = f"{rotate_text}缩放: {zoom_percent}%"
        self.status_label.config(text=status_text)

    def center_image(self):
        """居中显示图片"""
        if not self.current_photo:
            return

        # 获取Canvas尺寸
        canvas_width = self.canvas.winfo_width()
        canvas_height = self.canvas.winfo_height()

        if canvas_width <= 1 or canvas_height <= 1:
            return

        # 计算图片位置
        img_width = self.display_size[0] * self.zoom_level
        img_height = self.display_size[1] * self.zoom_level

        # 计算居中位置
        x = max(canvas_width, img_width) / 2
        y = max(canvas_height, img_height) / 2

        # 移动图片到中心
        self.canvas.coords(self.image_id, x, y)

        # 调整滚动区域
        self.canvas.config(
            scrollregion=(0, 0, max(canvas_width, img_width), max(canvas_height, img_height))
        )

    def zoom_in(self):
        """放大图片"""
        if self.zoom_level < self.max_zoom:
            self.zoom_level += self.zoom_step
            self.apply_zoom()

    def zoom_out(self):
        """缩小图片"""
        if self.zoom_level > self.min_zoom:
            self.zoom_level -= self.zoom_step
            self.apply_zoom()

    def reset_zoom(self):
        """重置缩放"""
        self.zoom_level = 1.0
        self.apply_zoom()
        self.center_image()

    def apply_zoom(self):
        """应用缩放"""
        if not self.original_image or not self.current_photo:
            return

        # 计算新尺寸
        new_width = int(self.display_size[0] * self.zoom_level)
        new_height = int(self.display_size[1] * self.zoom_level)

        # 调整图片大小
        if self.rotated_image:
            resized_img = self.rotated_image.resize((new_width, new_height), Image.Resampling.LANCZOS)
        else:
            resized_img = self.original_image.resize((new_width, new_height), Image.Resampling.LANCZOS)

        # 更新图片
        self.current_photo = ImageTk.PhotoImage(resized_img)
        self.canvas.itemconfig(self.image_id, image=self.current_photo)

        # 更新Canvas滚动区域
        canvas_width = self.canvas.winfo_width()
        canvas_height = self.canvas.winfo_height()

        self.canvas.config(
            scrollregion=(0, 0, max(canvas_width, new_width), max(canvas_height, new_height))
        )

        # 更新状态标签
        self.update_status_label()

    def rotate_image(self, angle):
        """旋转图片"""
        if not self.original_image:
            return

        # 更新旋转角度（保持0-360度之间）
        self.current_rotate_angle = (self.current_rotate_angle + angle) % 360

        # 按"累计角度"从原图重新旋转
        # 修正：原写法始终用单次 angle 旋转原图，连按两次 R 只会转 90°，
        # 但状态栏已显示 180°，导致看到的角度和实际保存的图不一致。
        if self.current_rotate_angle == 0:
            self.rotated_image = self.original_image.copy()
        else:
            self.rotated_image = self.original_image.rotate(
                self.current_rotate_angle, expand=True, resample=Image.Resampling.BICUBIC
            )

        # 标记图片已修改
        self.image_modified = True
        self.save_rotation_btn.config(state=tk.NORMAL)

        # 重新应用缩放
        self.display_size = self.rotated_image.size
        self.apply_zoom()

        # 更新状态
        self.update_status_label()

    def save_rotation(self):
        """保存旋转后的图片到文件"""
        if not self.original_image or not self.image_modified:
            return

        image_path = self.image_paths[self.current_index]

        try:
            # 保存旋转后的图片
            self.rotated_image.save(str(image_path))

            # 更新原始图片
            self.original_image = self.rotated_image.copy()

            # 重置状态
            self.image_modified = False
            self.save_rotation_btn.config(state=tk.DISABLED)

            # 清除旋转角度（因为已经保存到文件了）
            self.current_rotate_angle = 0
            self.update_status_label()

            # 显示成功消息
            self.show_temp_message("旋转已保存", is_error=False)

            # 重新加载图片（使用新的旋转状态）
            self.load_current_image()

        except Exception as e:
            self.show_temp_message(f"保存失败: {str(e)}", is_error=True)

    def show_previous_image(self):
        """显示上一张图片"""
        if len(self.image_paths) <= 1 or self.is_loading:
            return

        self.current_index -= 1
        if self.current_index < 0:
            self.current_index = len(self.image_paths) - 1

        # 重置旋转状态
        self.current_rotate_angle = 0
        self.image_modified = False
        self.save_rotation_btn.config(state=tk.DISABLED)

        self.load_current_image()
        self.preload_neighbor_images()

    def show_next_image(self):
        """显示下一张图片"""
        if len(self.image_paths) <= 1 or self.is_loading:
            return

        self.current_index += 1
        if self.current_index >= len(self.image_paths):
            self.current_index = 0

        # 重置旋转状态
        self.current_rotate_angle = 0
        self.image_modified = False
        self.save_rotation_btn.config(state=tk.DISABLED)

        self.load_current_image()
        self.preload_neighbor_images()

    def toggle_fast_mode(self):
        """切换快速模式"""
        current_text = self.fast_mode_btn.cget("text")
        if "快速" in current_text:
            # 切换到高质量模式
            self.fast_mode_btn.config(text="🖼️ 高质量模式")
            self.load_current_image(use_fast_mode=False)
        else:
            # 切换到快速模式
            self.fast_mode_btn.config(text="⚡ 快速模式")
            self.load_current_image(use_fast_mode=True)

    def on_key_press(self, event):
        """键盘按键事件"""
        key = event.keysym.lower()

        if key == 'left' or key == 'prior' or key == 'up':  # 左箭头或PageUp或上箭头
            self.show_previous_image()
        elif key == 'right' or key == 'next' or key == 'down':  # 右箭头或PageDown或下箭头
            self.show_next_image()
        elif key == 'delete' or key == 'backspace':
            self.move_to_pending_folder()
        elif key == 'escape':
            self.window.destroy()
        elif key == 'plus' or key == 'equal' or key == 'add':  # +键或=键或小键盘+
            self.zoom_in()
        elif key == 'minus' or key == 'subtract':  # -键或小键盘-
            self.zoom_out()
        elif key == '0':  # 0键重置缩放
            self.reset_zoom()
        elif key == 'r':  # R键右转
            self.rotate_image(90)
        elif key == 'l':  # L键左转
            self.rotate_image(-90)
        elif key == 's':  # S键保存旋转
            self.save_rotation()
        elif key == 'f11':  # F11全屏
            self.toggle_fullscreen()
        elif key == 'f':  # F键切换快速模式
            self.toggle_fast_mode()
        elif key == 'm':  # M键移动到暂定文件夹
            self.move_to_pending_folder()

    def on_mousewheel(self, event):
        """鼠标滚轮事件（Windows）"""
        if event.state & 0x1:  # 按住Shift键时水平滚动
            self.canvas.xview_scroll(-1 * (event.delta // 120), "units")
        elif event.state & 0x4:  # 按住Ctrl键时缩放
            if event.delta > 0:
                self.zoom_in()
            else:
                self.zoom_out()
        else:  # 正常垂直滚动
            # 优化滚动：使用更小的滚动单位
            self.canvas.yview_scroll(-1 * (event.delta // 40), "units")

    def on_mousewheel_linux(self, event):
        """鼠标滚轮事件（Linux）"""
        if event.num == 4:  # 向上滚动
            if event.state & 0x4:  # 按住Ctrl键时缩放
                self.zoom_in()
            else:
                self.canvas.yview_scroll(-1, "units")
        elif event.num == 5:  # 向下滚动
            if event.state & 0x4:  # 按住Ctrl键时缩放
                self.zoom_out()
            else:
                self.canvas.yview_scroll(1, "units")

    def start_pan(self, event):
        """开始平移图片"""
        self.pan_start_x = event.x
        self.pan_start_y = event.y
        self.canvas.config(cursor="fleur")
        self.is_panning = True

    def pan_image(self, event):
        """平移图片"""
        if self.is_panning:
            # 计算移动距离
            dx = event.x - self.pan_start_x
            dy = event.y - self.pan_start_y

            # 移动Canvas视图
            self.canvas.xview_scroll(-dx, "pixels")
            self.canvas.yview_scroll(-dy, "pixels")

            # 更新起始位置
            self.pan_start_x = event.x
            self.pan_start_y = event.y

    def stop_pan(self, event):
        """停止平移图片"""
        self.canvas.config(cursor="")
        self.is_panning = False

    def reset_zoom_and_position(self, event):
        """双击重置缩放和位置"""
        self.reset_zoom()
        self.center_image()

    def toggle_fullscreen(self):
        """切换全屏模式"""
        current_state = self.window.attributes('-fullscreen')
        self.window.attributes('-fullscreen', not current_state)

    def move_to_pending_folder(self):
        """将当前图片移动到暂定文件夹 - 无确认直接移动"""
        if not self.image_paths:
            return

        image_path = self.image_paths[self.current_index]

        # 获取当前文件夹
        current_folder = image_path.parent

        # 创建或获取暂定文件夹
        pending_folder = current_folder / "暂定"
        try:
            # 创建暂定文件夹（如果不存在）
            pending_folder.mkdir(exist_ok=True)

            # 移动文件到暂定文件夹
            dest_path = pending_folder / image_path.name

            # 处理文件名冲突
            counter = 1
            while dest_path.exists():
                name_parts = image_path.stem.split('_')
                if len(name_parts) > 1 and name_parts[-1].isdigit():
                    base_name = '_'.join(name_parts[:-1])
                else:
                    base_name = image_path.stem

                dest_path = pending_folder / f"{base_name}_{counter}{image_path.suffix}"
                counter += 1

            # 保存当前索引，用于决定显示哪张图片
            old_index = self.current_index

            # 移动文件
            shutil.move(str(image_path), str(dest_path))

            # 从列表中移除
            del self.image_paths[old_index]

            # 调用回调函数更新主窗口
            if self.update_callback:
                self.update_callback()

            # 如果没有图片了，关闭窗口
            if not self.image_paths:
                self.window.destroy()
                return

            # 调整当前索引 - 如果删除的是最后一张，显示前一张
            if self.current_index >= len(self.image_paths):
                self.current_index = max(0, len(self.image_paths) - 1)

            # 重新加载当前图片
            self.load_current_image()
            self.preload_neighbor_images()

            # 更新窗口标题
            self.window.title(f"图片查看器 ({self.current_index + 1}/{len(self.image_paths)})")

            # 显示操作成功的短暂提示
            self.show_temp_message(f"已移动到暂定文件夹: {image_path.name}")

        except Exception as e:
            print(f"移动文件到暂定文件夹失败: {e}")
            # 只显示错误消息，不弹窗确认
            self.show_temp_message(f"移动失败: {str(e)}", is_error=True)

    def show_temp_message(self, message, is_error=False, duration=2000):
        """显示临时消息"""
        # 创建临时消息标签
        if hasattr(self, 'temp_message_label'):
            self.temp_message_label.destroy()

        color = "#ff5555" if is_error else "#55ff55"
        self.temp_message_label = tk.Label(
            self.canvas,
            text=message,
            font=('Arial', 10),
            bg='black',
            fg=color,
            padx=10,
            pady=5
        )

        # 将消息放在Canvas中心偏下的位置
        canvas_width = self.canvas.winfo_width()
        canvas_height = self.canvas.winfo_height()

        if canvas_width > 1 and canvas_height > 1:
            x = canvas_width // 2
            y = canvas_height - 50

            # 创建文本对象
            self.temp_message_id = self.canvas.create_window(
                x, y,
                window=self.temp_message_label,
                anchor="center"
            )

            # 定时移除消息
            self.window.after(duration, self.remove_temp_message)

    def remove_temp_message(self):
        """移除临时消息"""
        if hasattr(self, 'temp_message_id'):
            self.canvas.delete(self.temp_message_id)
            if hasattr(self, 'temp_message_label'):
                self.temp_message_label.destroy()

    def on_closing(self):
        """窗口关闭事件"""
        self.image_loader.shutdown()
        # 释放图片引用
        self.original_image = None
        self.rotated_image = None
        self.current_photo = None
        self.window.destroy()

    def format_size(self, size):
        """格式化文件大小"""
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size < 1024.0:
                return f"{size:.1f} {unit}"
            size /= 1024.0
        return f"{size:.1f} TB"


class ImageSimilarityDetector:
    """图片相似度检测器"""

    def __init__(self):
        self.image_hashes = {}
        self.hash_size = 8  # 感知哈希的大小，8x8=64位哈希

    def calculate_hash(self, image_path):
        """计算图片的感知哈希"""
        try:
            # 检查缓存
            cache_key = str(image_path)
            if cache_key in self.image_hashes:
                return self.image_hashes[cache_key]

            # 加载图片
            ext = image_path.suffix.lower()

            if ext in {'.cr2', '.cr3', '.nef', '.arw', '.dng', '.raw', '.raf', '.orf', '.pef', '.sr2'}:
                # RAW格式文件
                with rawpy.imread(str(image_path)) as raw:
                    rgb = raw.postprocess(
                        use_camera_wb=True,
                        half_size=True,
                        output_bps=8,
                        output_color=rawpy.ColorSpace.sRGB,
                        bright=1.2
                    )
                    img = Image.fromarray(rgb)
            else:
                # 普通图片格式
                img = Image.open(image_path)
                if img.mode in ('RGBA', 'LA', 'P'):
                    img = img.convert('RGB')

            # 计算感知哈希
            img_hash = imagehash.phash(img, hash_size=self.hash_size)
            self.image_hashes[cache_key] = img_hash
            return img_hash

        except Exception as e:
            print(f"计算图片哈希失败 {image_path}: {e}")
            return None

    def calculate_similarity(self, hash1, hash2):
        """计算两个哈希值的相似度（0-1，1表示完全相同）"""
        if hash1 is None or hash2 is None:
            return 0

        # 计算汉明距离
        hamming_distance = hash1 - hash2

        # 转换为相似度（0-1）
        max_distance = 64  # 64位哈希的最大汉明距离
        similarity = 1 - (hamming_distance / max_distance)

        return similarity

    def find_similar_groups(self, image_paths, similarity_threshold=0.85, min_group_size=2):
        """找出相似的图片组

        Args:
            image_paths: 图片路径列表
            similarity_threshold: 相似度阈值（0-1），默认0.85
            min_group_size: 最小分组大小，默认2（小于此数量的不单独创建文件夹）

        Returns:
            分组列表，每个分组是一个图片路径列表
        """
        print(f"开始计算图片相似度，共 {len(image_paths)} 张图片")

        # 计算所有图片的哈希值
        hashes = {}
        for img_path in image_paths:
            img_hash = self.calculate_hash(img_path)
            if img_hash is not None:
                hashes[img_path] = img_hash

        print(f"成功计算了 {len(hashes)} 张图片的哈希值")

        # 用于标记图片是否已被分组
        grouped = {img_path: False for img_path in hashes.keys()}
        groups = []

        # 找出相似图片组
        for img_path, img_hash in hashes.items():
            if grouped[img_path]:
                continue

            # 寻找与当前图片相似的其他图片
            similar_images = [img_path]

            for other_path, other_hash in hashes.items():
                if other_path == img_path or grouped[other_path]:
                    continue

                similarity = self.calculate_similarity(img_hash, other_hash)
                if similarity >= similarity_threshold:
                    similar_images.append(other_path)
                    grouped[other_path] = True

            # 如果找到相似图片，标记当前图片
            if len(similar_images) > 1:
                grouped[img_path] = True
                groups.append(similar_images)

        # 过滤掉太小的分组
        filtered_groups = [group for group in groups if len(group) >= min_group_size]

        print(f"找到 {len(filtered_groups)} 个相似图片组")
        for i, group in enumerate(filtered_groups):
            print(f"  组{i + 1}: {len(group)} 张图片")
            for img_path in group[:3]:  # 只显示前3个
                print(f"    - {img_path.name}")
            if len(group) > 3:
                print(f"    - ... 还有 {len(group) - 3} 张")

        return filtered_groups


class StableRawBatchPreviewer:
    def __init__(self, root):
        self.root = root
        self.root.title("图片批量预览工具 v9.0 - 新增筛选、流畅滚动和图片旋转功能")
        self.root.geometry("1400x800")

        # 设置窗口最小尺寸
        self.root.minsize(1000, 600)

        # 存储变量
        self.current_folder = Path.home()
        self.image_files = []
        self.image_thumbnails = {}  # 存储缩略图PhotoImage对象
        self.thumbnail_widgets = {}  # 存储缩略图相关部件
        self.selected_images = set()  # 选中的图片
        self.running = True
        self.image_viewer_windows = []  # 存储图片查看器窗口

        # 文件类型筛选
        self.file_types = {
            "所有文件": [],
            "RAW格式": ['.cr2', '.cr3', '.nef', '.arw', '.dng', '.raw', '.raf', '.orf', '.pef', '.sr2',
                        '.rw2', '.rwl', '.srf', '.sr2', '.mrw', '.mfw', '.mef', '.mos', '.kdc', '.dcs',
                        '.drf', '.raw', '.bay', '.cap', '.iiq', '.eip', '.fff', '.erf', '.3fr'],
            "JPEG格式": ['.jpg', '.jpeg', '.jfif', '.pjpeg', '.pjp'],
            "PNG格式": ['.png'],
            "TIFF格式": ['.tiff', '.tif'],
            "其他格式": ['.bmp', '.gif', '.webp', '.ico', '.svg', '.heic', '.heif']
        }
        self.current_file_type = "所有文件"

        # 图片相似度检测器
        self.similarity_detector = ImageSimilarityDetector()

        # 线程控制
        self.executor = None
        self.futures = {}
        self.loading_active = False
        self.layout_pending = False
        self.refresh_in_progress = False  # 防止重复刷新

        # 支持的图片格式（包括RAW和常见格式）
        self.supported_extensions = set()
        for extensions in self.file_types.values():
            self.supported_extensions.update(extensions)

        # 滚动优化
        self.scroll_job = None
        self.last_scroll_time = 0
        self.scroll_delay = 20  # 滚动延迟，减少重绘次数

        # 缩略图设置
        self.thumbnail_size = 200
        self.thumbnails_per_row = 6
        self.max_workers = 4  # 增加工作线程数

        # 设置样式
        self.setup_styles()

        # 创建UI
        self.create_widgets()

        # 绑定事件
        self.bind_events()

        # 初始状态
        self.status_label.config(text="就绪 - 选择文件夹开始预览图片")

    def setup_styles(self):
        """设置样式"""
        style = ttk.Style()
        style.theme_use('clam')

        # 自定义颜色
        self.bg_color = '#1e1e1e'
        self.fg_color = '#e0e0e0'
        self.accent_color = '#007acc'
        self.secondary_bg = '#252526'
        self.highlight_color = '#37373d'
        self.selection_color = '#264f78'

        # 配置根窗口
        self.root.configure(bg=self.bg_color)

        # 配置样式
        style.configure('Custom.TFrame', background=self.bg_color)
        style.configure('Custom.TLabel', background=self.bg_color, foreground=self.fg_color)
        style.configure('Custom.TButton', background=self.secondary_bg)
        style.configure('Treeview',
                        background=self.secondary_bg,
                        foreground=self.fg_color,
                        fieldbackground=self.secondary_bg)
        style.map('Treeview', background=[('selected', self.accent_color)])

    def create_widgets(self):
        """创建UI组件"""
        # 主容器
        main_container = ttk.Frame(self.root, style='Custom.TFrame')
        main_container.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # 顶部工具栏
        toolbar = ttk.Frame(main_container, style='Custom.TFrame')
        toolbar.pack(fill=tk.X, pady=(0, 15))

        # 文件夹选择按钮
        folder_btn_frame = ttk.Frame(toolbar, style='Custom.TFrame')
        folder_btn_frame.pack(side=tk.LEFT, padx=(0, 20))

        self.folder_btn = ttk.Button(folder_btn_frame, text="📂 选择文件夹",
                                     command=self.select_folder, width=15)
        self.folder_btn.pack(side=tk.LEFT)

        # 当前路径显示
        self.path_label = ttk.Label(folder_btn_frame, text=str(self.current_folder),
                                    style='Custom.TLabel', cursor="hand2", width=50)
        self.path_label.pack(side=tk.LEFT, padx=(10, 0))
        self.path_label.bind("<Button-1>", lambda e: self.select_folder())

        # 文件类型筛选
        filter_frame = ttk.Frame(toolbar, style='Custom.TFrame')
        filter_frame.pack(side=tk.LEFT, padx=10)

        ttk.Label(filter_frame, text="文件类型:", style='Custom.TLabel').pack(side=tk.LEFT, padx=(0, 5))

        self.filter_var = tk.StringVar(value="所有文件")
        self.filter_combo = ttk.Combobox(filter_frame, textvariable=self.filter_var,
                                         values=list(self.file_types.keys()),
                                         state="readonly", width=12)
        self.filter_combo.pack(side=tk.LEFT)
        self.filter_combo.bind("<<ComboboxSelected>>", self.on_filter_change)

        # 刷新按钮 - 防止重复点击
        self.refresh_btn = ttk.Button(toolbar, text="🔄 刷新", command=self.safe_refresh)
        self.refresh_btn.pack(side=tk.LEFT, padx=5)

        # 停止加载按钮
        self.stop_btn = ttk.Button(toolbar, text="⏹️ 停止加载",
                                   command=self.stop_loading, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=5)

        # 智能合并按钮
        self.smart_merge_btn = ttk.Button(toolbar, text="🤖 智能合并相似图片",
                                          command=self.smart_merge_similar_images, state=tk.DISABLED)
        self.smart_merge_btn.pack(side=tk.LEFT, padx=5)

        # 移动到暂定文件夹按钮
        self.move_to_pending_btn = ttk.Button(toolbar, text="📂 移动到暂定文件夹",
                                              command=self.move_selected_to_pending_folder, state=tk.DISABLED)
        self.move_to_pending_btn.pack(side=tk.LEFT, padx=5)

        # 控制按钮区域
        control_frame = ttk.Frame(toolbar, style='Custom.TFrame')
        control_frame.pack(side=tk.RIGHT)

        # 批量操作按钮
        self.select_all_btn = ttk.Button(control_frame, text="全选",
                                         command=self.select_all_images, state=tk.DISABLED)
        self.select_all_btn.pack(side=tk.LEFT, padx=5)

        self.deselect_all_btn = ttk.Button(control_frame, text="取消全选",
                                           command=self.deselect_all_images, state=tk.DISABLED)
        self.deselect_all_btn.pack(side=tk.LEFT, padx=5)

        self.open_selected_btn = ttk.Button(control_frame, text="打开选中",
                                            command=self.open_selected_images, state=tk.DISABLED)
        self.open_selected_btn.pack(side=tk.LEFT, padx=5)

        # 统计信息
        stats_frame = ttk.Frame(toolbar, style='Custom.TFrame')
        stats_frame.pack(side=tk.RIGHT, padx=(0, 20))

        self.stats_label = ttk.Label(stats_frame, text="未选择文件夹", style='Custom.TLabel')
        self.stats_label.pack()

        # 缩略图大小控制
        size_frame = ttk.Frame(toolbar, style='Custom.TFrame')
        size_frame.pack(side=tk.RIGHT, padx=20)

        ttk.Label(size_frame, text="缩略图大小:", style='Custom.TLabel').pack(side=tk.LEFT, padx=(0, 5))

        self.size_var = tk.IntVar(value=200)
        size_options = [150, 200, 250, 300]
        self.size_combo = ttk.Combobox(size_frame, textvariable=self.size_var,
                                       values=size_options, state="readonly", width=8)
        self.size_combo.pack(side=tk.LEFT)
        self.size_combo.bind("<<ComboboxSelected>>", self.on_thumbnail_size_change)

        # 缩略图显示区域容器
        thumb_container = ttk.Frame(main_container, style='Custom.TFrame')
        thumb_container.pack(fill=tk.BOTH, expand=True)

        # 创建Canvas和滚动条用于缩略图显示
        self.canvas = tk.Canvas(thumb_container, bg=self.bg_color, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(thumb_container, orient="vertical", command=self.on_scroll)

        # 配置Canvas滚动
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        # 创建内部框架用于放置缩略图
        self.inner_frame = ttk.Frame(self.canvas, style='Custom.TFrame')
        self.canvas_frame = self.canvas.create_window((0, 0), window=self.inner_frame, anchor="nw")

        # 使用grid布局管理inner_frame
        self.inner_frame.grid_rowconfigure(0, weight=1)
        self.inner_frame.grid_columnconfigure(0, weight=1)

        # 添加加载提示
        self.loading_label = ttk.Label(self.inner_frame, text="选择文件夹后，图片将显示在这里",
                                       style='Custom.TLabel', font=('Arial', 12))
        self.loading_label.grid(row=0, column=0, sticky="nsew", pady=50)

        # 布局
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # 底部状态栏
        status_frame = ttk.Frame(main_container, style='Custom.TFrame')
        status_frame.pack(fill=tk.X, pady=(15, 0))

        # 进度条
        self.progress = ttk.Progressbar(status_frame, mode='determinate')
        self.progress.pack(fill=tk.X, pady=(0, 5))
        self.progress['value'] = 0

        # 状态标签
        self.status_label = ttk.Label(status_frame, text="就绪", style='Custom.TLabel')
        self.status_label.pack(anchor=tk.W)

        # 绑定Canvas大小变化事件
        self.canvas.bind("<Configure>", self.on_canvas_configure)

    def bind_events(self):
        """绑定事件"""
        # 鼠标滚轮滚动 - 优化滚动流畅性
        self.canvas.bind_all("<MouseWheel>", self.on_mousewheel)
        self.canvas.bind_all("<Shift-MouseWheel>", self.on_shift_mousewheel)

        # Ctrl+滚轮缩放缩略图
        self.canvas.bind_all("<Control-MouseWheel>", self.on_ctrl_mousewheel)

        # Linux系统的事件绑定
        self.canvas.bind_all("<Control-Button-4>", self.on_ctrl_mousewheel_linux)  # Ctrl+向上滚
        self.canvas.bind_all("<Control-Button-5>", self.on_ctrl_mousewheel_linux)  # Ctrl+向下滚

        # 窗口关闭事件
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

    def on_canvas_configure(self, event):
        """Canvas大小变化时重新布局缩略图"""
        if event.width > 0 and self.loading_active:
            canvas_width = event.width
            thumbnail_width = self.thumbnail_size + 40
            self.thumbnails_per_row = max(1, canvas_width // thumbnail_width)

            # 延迟重新布局
            if not self.layout_pending:
                self.layout_pending = True
                self.root.after(100, self.safe_layout)

    def on_scroll(self, *args):
        """优化滚动函数，减少割裂感"""
        # 取消之前的滚动任务
        if self.scroll_job:
            self.root.after_cancel(self.scroll_job)

        # 延迟执行实际滚动
        self.scroll_job = self.root.after(self.scroll_delay, self._do_scroll, *args)

    def _do_scroll(self, *args):
        """执行实际滚动"""
        self.canvas.yview(*args)
        self.scroll_job = None

    def safe_layout(self):
        """安全的布局函数"""
        self.layout_pending = False
        self.layout_thumbnails()

    def on_mousewheel(self, event):
        """鼠标滚轮事件 - 优化流畅性"""
        # 使用更平滑的滚动
        if event.delta > 0:
            self.canvas.yview_scroll(-2, "units")
        else:
            self.canvas.yview_scroll(2, "units")
        return "break"  # 阻止事件传递

    def on_shift_mousewheel(self, event):
        """Shift+鼠标滚轮水平滚动"""
        if event.delta > 0:
            self.canvas.xview_scroll(-1, "units")
        else:
            self.canvas.xview_scroll(1, "units")

    def on_ctrl_mousewheel(self, event):
        """Ctrl+鼠标滚轮 - 缩放缩略图 (Windows/Mac)"""
        if event.delta > 0:
            # 向上滚动 - 放大缩略图
            self.adjust_thumbnail_size(increase=True)
        else:
            # 向下滚动 - 缩小缩略图
            self.adjust_thumbnail_size(increase=False)
        return "break"  # 阻止默认滚动行为

    def on_ctrl_mousewheel_linux(self, event):
        """Ctrl+鼠标滚轮 - 缩放缩略图 (Linux)"""
        if event.num == 4:  # 向上滚动
            self.adjust_thumbnail_size(increase=True)
        else:  # event.num == 5，向下滚动
            self.adjust_thumbnail_size(increase=False)
        return "break"  # 阻止默认滚动行为

    def on_filter_change(self, event=None):
        """文件类型筛选改变事件"""
        self.current_file_type = self.filter_var.get()
        if self.current_folder and self.current_folder.exists():
            self.refresh_folder()

    def adjust_thumbnail_size(self, increase=True):
        """调整缩略图大小"""
        # 定义缩略图大小调整步长
        step = 20

        # 计算新的大小
        if increase:
            new_size = self.thumbnail_size + step
        else:
            new_size = self.thumbnail_size - step

        # 限制大小范围（50-500像素）
        new_size = max(50, min(500, new_size))

        # 如果大小没有变化，直接返回
        if new_size == self.thumbnail_size:
            return

        # 更新缩略图大小
        self.thumbnail_size = new_size

        # 修正：窗口宽度不变时 <Configure> 不会触发，列数会停在旧值，
        # 缩略图变大后右侧几张会被裁到可视区外面（页面没有横向滚动条）。
        # 这里按当前画布宽度重算每行列数。
        canvas_width = self.canvas.winfo_width()
        if canvas_width > 200:  # 小于这个值说明画布还没渲染完成，别去改列数
            self.thumbnails_per_row = max(1, canvas_width // (self.thumbnail_size + 40))

        # 更新组合框的值
        self.size_var.set(new_size)

        # 显示调整信息
        self.status_label.config(text=f"缩略图大小调整为: {new_size}px")

        # 清空缩略图缓存
        self.image_thumbnails.clear()

        # 如果已有图片文件，重新生成所有缩略图
        if self.image_files:
            self.status_label.config(text="正在重新生成缩略图...")
            self.progress['value'] = 0
            self.progress['maximum'] = len(self.image_files)
            self.progress.pack(fill=tk.X, pady=(0, 5))

            # 重新加载缩略图
            self.load_thumbnails_batch()

    def safe_refresh(self):
        """安全的刷新函数，防止重复点击"""
        if not self.refresh_in_progress:
            self.refresh_in_progress = True
            self.refresh_btn.config(state=tk.DISABLED)
            self.refresh_folder()
            self.root.after(1000, self.enable_refresh_button)  # 1秒后重新启用刷新按钮

    def enable_refresh_button(self):
        """重新启用刷新按钮"""
        self.refresh_in_progress = False
        self.refresh_btn.config(state=tk.NORMAL)

    def select_folder(self):
        """选择文件夹"""
        folder = filedialog.askdirectory(initialdir=str(self.current_folder))
        if folder:
            self.load_folder(Path(folder))

    def load_folder(self, folder_path):
        """加载文件夹中的所有图片"""
        # 停止之前的加载
        self.stop_loading()

        # 重置状态
        self.current_folder = folder_path
        self.image_files = []
        self.image_thumbnails.clear()
        self.thumbnail_widgets.clear()
        self.selected_images.clear()

        # 更新UI
        self.path_label.config(text=str(folder_path))
        self.clear_thumbnail_display()
        self.status_label.config(text="正在扫描文件夹...")
        self.progress['value'] = 0
        self.progress.pack(fill=tk.X, pady=(0, 5))

        # 禁用控制按钮
        self.select_all_btn.config(state=tk.DISABLED)
        self.deselect_all_btn.config(state=tk.DISABLED)
        self.open_selected_btn.config(state=tk.DISABLED)
        self.move_to_pending_btn.config(state=tk.DISABLED)
        self.smart_merge_btn.config(state=tk.DISABLED)

        # 启用停止按钮
        self.stop_btn.config(state=tk.NORMAL)

        # 创建新的线程池
        self.executor = ThreadPoolExecutor(max_workers=self.max_workers)
        self.futures = {}
        self.loading_active = True

        # 扫描文件夹中的图片文件
        threading.Thread(target=self.scan_folder_thread, args=(folder_path,), daemon=True).start()

    def scan_folder_thread(self, folder_path):
        """在后台线程中扫描文件夹"""
        try:
            # 获取所有支持的图片文件
            all_files = []

            # 使用高效的文件搜索方法
            for file_path in folder_path.iterdir():
                if file_path.is_file():
                    ext = file_path.suffix.lower()
                    if ext in self.supported_extensions:
                        # 根据筛选条件过滤
                        if self.current_file_type == "所有文件":
                            all_files.append(file_path)
                        else:
                            # 检查扩展名是否在选定的文件类型中
                            if ext in self.file_types[self.current_file_type]:
                                all_files.append(file_path)

            # 排序
            all_files.sort(key=lambda x: x.name.lower())

            # 在主线程中更新文件列表
            self.root.after(0, self.update_file_list, all_files)

        except Exception as e:
            error_msg = f"扫描文件夹失败: {str(e)}"
            print(f"扫描错误: {traceback.format_exc()}")
            self.root.after(0, self.show_error, error_msg)
            self.root.after(0, self.reset_ui_state)

    def update_file_list(self, files):
        """更新文件列表并开始加载缩略图"""
        if not self.loading_active:
            return

        self.image_files = files

        # 更新统计信息
        count = len(self.image_files)
        if count == 0:
            self.stats_label.config(text="未找到图片文件")
            self.status_label.config(text="未找到支持的图片文件")
            self.progress['value'] = 0
            self.reset_ui_state()
            return

        self.stats_label.config(text=f"找到 {count} 个图片文件 ({self.current_file_type})")

        # 设置进度条最大值
        self.progress['maximum'] = count

        # 开始分批加载缩略图
        self.status_label.config(text=f"正在加载缩略图 (0/{count})...")

        # 清除加载提示
        if self.loading_label.winfo_ismapped():
            self.loading_label.grid_forget()

        # 计算每行缩略图数量
        if self.canvas.winfo_width() > 0:
            canvas_width = self.canvas.winfo_width()
            thumbnail_width = self.thumbnail_size + 40
            self.thumbnails_per_row = max(1, canvas_width // thumbnail_width)
        else:
            # 默认值
            self.thumbnails_per_row = 6

        # 分批加载缩略图
        self.load_thumbnails_batch()

    def load_thumbnails_batch(self, batch_size=12):
        """分批加载缩略图，避免卡死"""
        if not self.loading_active:
            return

        total_files = len(self.image_files)
        loaded_count = len(self.image_thumbnails)

        if loaded_count >= total_files:
            # 所有文件已加载
            self.status_label.config(text=f"已加载 {total_files} 个缩略图")
            self.progress['value'] = total_files
            self.reset_ui_state()

            # 最终布局一次
            self.root.after(500, self.safe_layout)
            return

        # 计算本次要加载的批次
        start_idx = loaded_count
        end_idx = min(start_idx + batch_size, total_files)

        # 提交批次任务
        for i in range(start_idx, end_idx):
            if not self.loading_active:
                break

            img_file = self.image_files[i]
            cache_key = str(img_file)

            if cache_key not in self.image_thumbnails:
                # 提交任务
                future = self.executor.submit(self.load_thumbnail_safe, img_file)
                self.futures[future] = img_file

        # 安排检查任务完成情况
        self.root.after(300, self.check_futures)

    def load_thumbnail_safe(self, image_path):
        """安全的缩略图加载函数，支持多种格式 - 优化亮度"""
        try:
            cache_key = str(image_path)

            # 检查缓存
            if cache_key in self.image_thumbnails:
                return image_path, self.image_thumbnails[cache_key]

            # 获取文件扩展名
            ext = image_path.suffix.lower()

            # 根据文件类型选择加载方式
            if ext in self.file_types["RAW格式"]:
                # RAW格式文件 - 优化亮度参数
                with rawpy.imread(str(image_path)) as raw:
                    # 使用优化的处理参数，获得更好的亮度表现
                    rgb = raw.postprocess(
                        use_camera_wb=True,  # 使用相机白平衡
                        half_size=True,  # 缩略图使用半尺寸
                        output_bps=8,
                        output_color=rawpy.ColorSpace.sRGB,
                        gamma=(2.2, 12.92),  # 使用更柔和的gamma曲线
                        no_auto_bright=False,  # 启用自动亮度调整
                        user_wb=None,
                        auto_bright_thr=0.01,  # 自动亮度调整阈值
                        bright=1.2,  # 适当提高亮度
                        highlight_mode=2,  # 线性高光模式
                        exp_shift=1.0,  # 曝光补偿
                        exp_preserve_highlights=0.8,  # 保护高光
                        no_auto_scale=False,  # 允许自动缩放
                        median_filter_passes=0,
                        use_auto_wb=False,
                        four_color_rgb=False
                    )

                    img = Image.fromarray(rgb)
            else:
                # 普通图片格式 - 直接加载
                try:
                    img = Image.open(image_path)
                    # 检查图片方向信息（EXIF）
                    try:
                        exif = img._getexif()
                        if exif is not None:
                            orientation = exif.get(0x0112)  # EXIF orientation tag
                            if orientation is not None:
                                # 根据方向信息自动旋转
                                if orientation == 3:
                                    img = img.rotate(180, expand=True)
                                elif orientation == 6:
                                    img = img.rotate(270, expand=True)
                                elif orientation == 8:
                                    img = img.rotate(90, expand=True)
                    except Exception as e:
                        print(f"读取EXIF信息失败: {e}")

                    if img.mode in ('RGBA', 'LA', 'P'):
                        img = img.convert('RGB')
                except Exception as e:
                    print(f"无法用PIL打开 {image_path}: {e}")
                    # 尝试用rawpy作为后备（某些特殊格式）
                    try:
                        with rawpy.imread(str(image_path)) as raw:
                            rgb = raw.postprocess(
                                use_camera_wb=True,
                                half_size=True,
                                output_bps=8,
                                output_color=rawpy.ColorSpace.sRGB,
                                bright=1.2  # 提高亮度
                            )
                            img = Image.fromarray(rgb)
                    except:
                        raise e

            # 生成缩略图
            img.thumbnail((self.thumbnail_size, self.thumbnail_size), Image.Resampling.LANCZOS)

            # 创建带边框的缩略图
            thumbnail = self.create_thumbnail_with_border(img)

            # 缓存
            self.image_thumbnails[cache_key] = thumbnail

            return image_path, thumbnail

        except Exception as e:
            print(f"无法加载 {image_path}: {e}")
            # 创建错误占位符
            error_img = Image.new('RGB', (self.thumbnail_size, self.thumbnail_size), color='#333333')
            thumbnail = ImageTk.PhotoImage(error_img)
            self.image_thumbnails[cache_key] = thumbnail
            return image_path, thumbnail

    def check_futures(self):
        """检查任务完成情况"""
        if not self.loading_active:
            return

        completed_futures = []

        for future in list(self.futures.keys()):
            if future.done():
                completed_futures.append(future)

                try:
                    img_file, thumbnail = future.result()
                    if thumbnail:
                        # 立即在主线程安排显示
                        self.root.after(0, self.display_thumbnail, img_file, thumbnail)
                except Exception as e:
                    print(f"处理结果失败: {e}")

        # 移除已完成的任务
        for future in completed_futures:
            if future in self.futures:
                del self.futures[future]

        # 更新进度
        loaded_count = len(self.image_thumbnails)
        total_files = len(self.image_files)

        if loaded_count < total_files:
            self.progress['value'] = loaded_count
            self.status_label.config(text=f"正在加载 ({loaded_count}/{total_files})...")

            # 如果待处理任务数太少，就添加新任务
            if len(self.futures) < 2:
                self.root.after(100, self.load_thumbnails_batch)
            else:
                self.root.after(300, self.check_futures)
        else:
            # 所有文件已加载完成
            self.status_label.config(text=f"已加载 {total_files} 个缩略图")
            self.progress['value'] = total_files

            # 启用控制按钮
            self.select_all_btn.config(state=tk.NORMAL)
            self.deselect_all_btn.config(state=tk.NORMAL)
            self.open_selected_btn.config(state=tk.NORMAL)
            self.move_to_pending_btn.config(state=tk.NORMAL)
            self.smart_merge_btn.config(state=tk.NORMAL)

            # 最终布局一次
            self.root.after(500, self.safe_layout)

            # 延迟隐藏进度条
            self.root.after(2000, lambda: self.progress.pack_forget())

            # 禁用停止按钮
            self.stop_btn.config(state=tk.DISABLED)

    def create_thumbnail_with_border(self, img):
        """创建带边框的缩略图"""
        border_size = 2
        new_size = (self.thumbnail_size + border_size * 2, self.thumbnail_size + border_size * 2)

        # 创建新图像
        new_img = Image.new('RGB', new_size, color=self.bg_color)

        # 计算位置使原图居中
        x = (new_size[0] - img.width) // 2
        y = (new_size[1] - img.height) // 2

        # 粘贴原图
        new_img.paste(img, (x, y))

        # 转换为PhotoImage
        return ImageTk.PhotoImage(new_img)

    def display_thumbnail(self, image_path, thumbnail):
        """显示缩略图"""
        try:
            # 获取文件索引
            index = self.image_files.index(image_path)
        except ValueError:
            # 文件不在列表中，跳过
            return
        except Exception as e:
            print(f"查找文件索引失败 {image_path}: {e}")
            return

        try:
            # 创建缩略图容器框架
            thumb_frame = tk.Frame(self.inner_frame, bg=self.bg_color, relief=tk.FLAT, bd=0)

            # 创建图片标签 - 使用tk.Label以便设置背景色
            label = tk.Label(thumb_frame, image=thumbnail, cursor="hand2",
                             bg=self.bg_color, bd=2, relief=tk.RAISED)
            label.image = thumbnail  # 保持引用
            label.pack(padx=5, pady=5)

            # 创建文件名标签
            filename = image_path.name
            if len(filename) > 20:
                filename = filename[:17] + "..."

            name_label = tk.Label(thumb_frame, text=filename, bg=self.bg_color,
                                  fg=self.fg_color, wraplength=self.thumbnail_size,
                                  justify=tk.CENTER)
            name_label.pack(padx=5, pady=(0, 5))

            # 创建文件信息标签
            try:
                stat = image_path.stat()
                size = self.format_size(stat.st_size)
                info_label = tk.Label(thumb_frame, text=size, bg=self.bg_color,
                                      fg='#888888', font=('Arial', 8))
                info_label.pack(padx=5, pady=(0, 5))
            except:
                pass

            # 存储部件引用
            cache_key = str(image_path)
            self.thumbnail_widgets[cache_key] = {
                'frame': thumb_frame,
                'label': label,
                'name_label': name_label,
                'info_label': info_label if 'info_label' in locals() else None,
                'image_path': image_path,
                'is_selected': False  # 添加选中状态标记
            }

            # 绑定事件
            label.bind("<Button-1>", lambda e, path=image_path: self.on_thumbnail_click(path))
            label.bind("<Double-Button-1>", lambda e, path=image_path: self.open_image(path))

            # 使用grid布局
            row = index // self.thumbnails_per_row
            col = index % self.thumbnails_per_row
            thumb_frame.grid(row=row, column=col, padx=5, pady=5, sticky="nw")

            # 更新Canvas的滚动区域
            self.canvas.update_idletasks()
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))

        except Exception as e:
            print(f"显示缩略图 {image_path} 时出错: {e}")
            traceback.print_exc()

    def layout_thumbnails(self):
        """重新布局缩略图"""
        if not self.thumbnail_widgets or self.thumbnails_per_row <= 0:
            return

        try:
            # 检查内部框架是否存在
            if not self.inner_frame.winfo_exists():
                return

            # 清除所有现有的网格布局
            for widget in self.inner_frame.winfo_children():
                widget.grid_forget()

            # 重新按网格排列
            for cache_key, widget_info in self.thumbnail_widgets.items():
                if not widget_info['frame'].winfo_exists():
                    continue

                # 找到对应的文件索引
                try:
                    img_file = widget_info['image_path']
                    index = self.image_files.index(img_file)

                    # 计算行和列
                    row = index // self.thumbnails_per_row
                    col = index % self.thumbnails_per_row

                    # 使用grid布局
                    widget_info['frame'].grid(row=row, column=col, padx=5, pady=5, sticky="nw")

                except ValueError:
                    continue

            # 更新Canvas的滚动区域
            self.canvas.update_idletasks()
            if self.canvas.winfo_exists():
                self.canvas.configure(scrollregion=self.canvas.bbox("all"))

        except Exception as e:
            print(f"布局缩略图时出错: {e}")
            traceback.print_exc()

    def clear_thumbnail_display(self):
        """清除所有缩略图显示"""
        # 停止所有加载
        self.stop_loading()

        # 清空缩略图部件字典
        self.thumbnail_widgets.clear()

        # 清空缩略图缓存
        self.image_thumbnails.clear()

        # 移除内部框架的所有子部件
        if self.inner_frame.winfo_exists():
            for widget in self.inner_frame.winfo_children():
                try:
                    widget.destroy()
                except:
                    pass

        # 重新添加加载提示
        self.loading_label = ttk.Label(self.inner_frame, text="选择文件夹后，图片将显示在这里",
                                       style='Custom.TLabel', font=('Arial', 12))
        self.loading_label.grid(row=0, column=0, sticky="nsew", pady=50)

        # 配置grid权重
        self.inner_frame.grid_rowconfigure(0, weight=1)
        self.inner_frame.grid_columnconfigure(0, weight=1)

        # 更新Canvas
        self.canvas.update_idletasks()
        if self.canvas.winfo_exists():
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def on_thumbnail_click(self, image_path):
        """缩略图点击事件"""
        cache_key = str(image_path)

        if cache_key in self.selected_images:
            # 取消选中
            self.selected_images.remove(cache_key)
            self.update_thumbnail_selection(image_path, False)
        else:
            # 选中
            self.selected_images.add(cache_key)
            self.update_thumbnail_selection(image_path, True)

    def update_thumbnail_selection(self, image_path, selected):
        """更新缩略图选择状态 - 使用更明显的视觉反馈"""
        cache_key = str(image_path)

        if cache_key in self.thumbnail_widgets:
            widget_info = self.thumbnail_widgets[cache_key]
            widget_info['is_selected'] = selected

            if selected:
                # 选中状态 - 使用更明显的边框和背景色
                widget_info['label'].config(
                    relief=tk.SOLID,
                    borderwidth=4,
                    bg=self.selection_color,
                    highlightbackground=self.accent_color,
                    highlightthickness=3
                )

                # 更新文件名标签颜色
                widget_info['name_label'].config(
                    bg=self.selection_color,
                    fg=self.fg_color,
                    font=('Arial', 9, 'bold')
                )

                # 更新文件信息标签颜色
                if widget_info['info_label']:
                    widget_info['info_label'].config(
                        bg=self.selection_color,
                        fg=self.fg_color
                    )

            else:
                # 未选中状态 - 恢复默认样式
                widget_info['label'].config(
                    relief=tk.RAISED,
                    borderwidth=2,
                    bg=self.bg_color,
                    highlightbackground=self.bg_color,
                    highlightthickness=0
                )

                # 恢复文件名标签颜色
                widget_info['name_label'].config(
                    bg=self.bg_color,
                    fg=self.fg_color,
                    font=('Arial', 9)
                )

                # 恢复文件信息标签颜色
                if widget_info['info_label']:
                    widget_info['info_label'].config(
                        bg=self.bg_color,
                        fg='#888888'
                    )

    def open_image(self, image_path):
        """打开单个图片（使用新的图片查看器）"""
        try:
            # 获取当前图片的索引
            current_index = self.image_files.index(image_path)

            # 创建图片查看器窗口
            viewer = ImageViewerWindow(
                self,
                self.image_files.copy(),  # 传递图片列表的副本
                current_index,
                self.refresh_folder  # 删除后的回调函数
            )

            # 存储窗口引用
            self.image_viewer_windows.append(viewer)

            # 当查看器窗口关闭时，从列表中移除
            def remove_viewer():
                if viewer in self.image_viewer_windows:
                    self.image_viewer_windows.remove(viewer)

            viewer.window.protocol("WM_DELETE_WINDOW", lambda: [viewer.on_closing(), remove_viewer()])

        except ValueError:
            messagebox.showerror("错误", "无法找到图片")

    def open_selected_images(self):
        """打开选中的所有图片"""
        if not self.selected_images:
            messagebox.showinfo("提示", "请先选择要打开的图片")
            return

        # 获取选中的图片路径列表
        selected_paths = []
        for cache_key in self.selected_images:
            for img_file in self.image_files:
                if str(img_file) == cache_key:
                    selected_paths.append(img_file)
                    break

        if not selected_paths:
            return

        # 打开第一张图片
        self.open_image(selected_paths[0])

    def smart_merge_similar_images(self):
        """智能合并相似图片到新文件夹中"""
        if not self.image_files:
            messagebox.showinfo("提示", "请先选择包含图片的文件夹")
            return

        # 询问相似度阈值
        similarity_threshold = simpledialog.askfloat(
            "相似度阈值",
            "请输入相似度阈值（0-1，建议0.8-0.9）\n默认值：0.85",
            initialvalue=0.85,
            minvalue=0.1,
            maxvalue=1.0
        )

        if similarity_threshold is None:  # 用户取消
            return

        # 询问最小分组大小
        min_group_size = simpledialog.askinteger(
            "最小分组大小",
            "请输入最小分组大小（至少2张图片才创建文件夹）\n默认值：2",
            initialvalue=2,
            minvalue=2,
            maxvalue=20
        )

        if min_group_size is None:  # 用户取消
            return

        # 创建新文件夹的名称
        folder_name = simpledialog.askstring(
            "文件夹名称",
            "请输入合并文件夹的基础名称\n（将自动添加组编号）\n默认值：相似图片",
            initialvalue="相似图片"
        )

        if folder_name is None or folder_name.strip() == "":  # 用户取消或输入空
            folder_name = "相似图片"

        # 显示进度
        self.status_label.config(text="正在分析图片相似度...")
        self.progress['value'] = 0
        self.progress['maximum'] = len(self.image_files)
        self.progress.pack(fill=tk.X, pady=(0, 5))

        # 在后台线程中执行相似度分析和分组
        threading.Thread(
            target=self._smart_merge_similar_images_thread,
            args=(similarity_threshold, min_group_size, folder_name),
            daemon=True
        ).start()

    def _smart_merge_similar_images_thread(self, similarity_threshold, min_group_size, folder_name):
        """在后台线程中智能合并相似图片"""
        try:
            # 找出相似图片组
            similar_groups = self.similarity_detector.find_similar_groups(
                self.image_files,
                similarity_threshold,
                min_group_size
            )

            # 在主线程中显示结果
            self.root.after(0, self._process_similar_groups, similar_groups, folder_name)

        except Exception as e:
            error_msg = f"分析图片相似度失败: {str(e)}"
            print(f"相似度分析错误: {traceback.format_exc()}")
            self.root.after(0, self.show_error, error_msg)

    def _process_similar_groups(self, similar_groups, folder_name):
        """处理相似图片组并创建文件夹"""
        if not similar_groups:
            self.status_label.config(text="未找到足够相似的图片组")
            messagebox.showinfo("完成", f"未找到足够相似的图片组（每组至少2张图片）")
            self.progress.pack_forget()
            return

        # 询问用户确认
        total_images = sum(len(group) for group in similar_groups)
        confirm_msg = f"找到 {len(similar_groups)} 个相似图片组，共 {total_images} 张图片\n\n是否要将这些图片合并到新文件夹中？"

        if not messagebox.askyesno("确认合并", confirm_msg):
            self.status_label.config(text="用户取消合并操作")
            self.progress.pack_forget()
            return

        # 统计移动结果
        moved_count = 0
        failed_count = 0
        failed_files = []

        # 创建合并文件夹
        base_folder = self.current_folder / folder_name
        try:
            base_folder.mkdir(exist_ok=True)
        except Exception as e:
            self.status_label.config(text=f"创建合并文件夹失败: {str(e)}")
            self.progress.pack_forget()
            return

        # 移动每个组的图片
        for i, group in enumerate(similar_groups):
            group_folder = base_folder / f"{folder_name}_组{i + 1}"

            try:
                # 创建组文件夹
                group_folder.mkdir(exist_ok=True)

                # 移动组内所有图片
                for img_path in group:
                    try:
                        # 移动文件到组文件夹
                        dest_path = group_folder / img_path.name

                        # 处理文件名冲突
                        counter = 1
                        while dest_path.exists():
                            name_parts = img_path.stem.split('_')
                            if len(name_parts) > 1 and name_parts[-1].isdigit():
                                base_name = '_'.join(name_parts[:-1])
                            else:
                                base_name = img_path.stem

                            dest_path = group_folder / f"{base_name}_{counter}{img_path.suffix}"
                            counter += 1

                        # 移动文件
                        shutil.move(str(img_path), str(dest_path))
                        moved_count += 1

                    except Exception as e:
                        print(f"移动文件 {img_path.name} 失败: {str(e)}")
                        failed_count += 1
                        failed_files.append((img_path.name, str(e)))

            except Exception as e:
                print(f"创建组文件夹失败: {str(e)}")
                failed_count += len(group)
                for img_path in group:
                    failed_files.append((img_path.name, f"文件夹创建失败: {str(e)}"))

        # 显示结果
        self.progress.pack_forget()

        if moved_count > 0:
            result_msg = f"已成功合并 {moved_count} 张图片到 {len(similar_groups)} 个文件夹中\n"
            result_msg += f"位置: {base_folder}"

            if failed_count > 0:
                result_msg += f"\n\n{failed_count} 张图片移动失败"

            self.status_label.config(text=f"合并完成: {moved_count} 张图片已合并")

            # 询问是否打开合并文件夹
            if messagebox.askyesno("合并完成", f"{result_msg}\n\n是否要打开合并文件夹？"):
                try:
                    # 打开文件夹
                    import subprocess
                    if sys.platform == "win32":
                        subprocess.run(f'explorer "{base_folder}"')
                    elif sys.platform == "darwin":
                        subprocess.run(['open', str(base_folder)])
                    else:
                        subprocess.run(['xdg-open', str(base_folder)])
                except:
                    pass

        else:
            self.status_label.config(text="合并失败，没有图片被移动")
            messagebox.showerror("合并失败", "没有图片被成功移动到合并文件夹")

        # 刷新文件夹
        self.refresh_folder()

    def refresh_folder(self):
        """刷新当前文件夹"""
        if not self.current_folder.exists():
            messagebox.showerror("错误", "当前文件夹不存在")
            return

        # 清除当前显示
        self.clear_thumbnail_display()

        # 重置状态但保持当前文件夹
        self.image_files = []
        self.selected_images.clear()

        # 更新UI
        self.status_label.config(text="正在刷新文件夹...")
        self.progress['value'] = 0
        self.progress.pack(fill=tk.X, pady=(0, 5))

        # 禁用控制按钮
        self.select_all_btn.config(state=tk.DISABLED)
        self.deselect_all_btn.config(state=tk.DISABLED)
        self.open_selected_btn.config(state=tk.DISABLED)
        self.move_to_pending_btn.config(state=tk.DISABLED)
        self.smart_merge_btn.config(state=tk.DISABLED)

        # 启用停止按钮
        self.stop_btn.config(state=tk.NORMAL)

        # 创建新的线程池
        self.executor = ThreadPoolExecutor(max_workers=self.max_workers)
        self.futures = {}
        self.loading_active = True

        # 重新扫描文件夹
        threading.Thread(target=self.scan_folder_thread, args=(self.current_folder,), daemon=True).start()

    def move_selected_to_pending_folder(self):
        """将选中的图片移动到暂定文件夹"""
        if not self.selected_images:
            messagebox.showinfo("提示", "请先选择要移动的图片")
            return

        # 询问用户是否确定移动
        if not messagebox.askyesno("移动确认", f"确定要将选中的 {len(self.selected_images)} 个文件移动到暂定文件夹吗？"):
            return

        # 获取选中的图片路径列表
        selected_paths = []
        for cache_key in self.selected_images:
            for img_file in self.image_files:
                if str(img_file) == cache_key:
                    selected_paths.append(img_file)
                    break

        if not selected_paths:
            return

        # 统计移动结果
        moved_count = 0
        failed_count = 0
        failed_files = []

        # 移动文件
        for img_path in selected_paths:
            try:
                # 获取当前文件夹
                current_folder = img_path.parent

                # 创建或获取暂定文件夹
                pending_folder = current_folder / "暂定"
                pending_folder.mkdir(exist_ok=True)

                # 移动文件到暂定文件夹
                dest_path = pending_folder / img_path.name

                # 处理文件名冲突
                counter = 1
                while dest_path.exists():
                    name_parts = img_path.stem.split('_')
                    if len(name_parts) > 1 and name_parts[-1].isdigit():
                        base_name = '_'.join(name_parts[:-1])
                    else:
                        base_name = img_path.stem

                    dest_path = pending_folder / f"{base_name}_{counter}{img_path.suffix}"
                    counter += 1

                # 移动文件
                shutil.move(str(img_path), str(dest_path))
                moved_count += 1

            except Exception as e:
                print(f"移动文件 {img_path.name} 失败: {str(e)}")
                failed_count += 1
                failed_files.append((img_path.name, str(e)))

        # 显示移动结果
        if failed_count > 0:
            result_msg = f"已成功移动 {moved_count} 个文件到'暂定'文件夹，{failed_count} 个文件移动失败"
            messagebox.showwarning("移动结果", result_msg)
        else:
            result_msg = f"已成功移动 {moved_count} 个文件到'暂定'文件夹"

        # 刷新文件夹
        self.refresh_folder()

    def select_all_images(self):
        """全选所有图片"""
        for img_file in self.image_files:
            cache_key = str(img_file)
            if cache_key not in self.selected_images:
                self.selected_images.add(cache_key)
                self.update_thumbnail_selection(img_file, True)

    def deselect_all_images(self):
        """取消全选所有图片"""
        for img_file in self.image_files:
            cache_key = str(img_file)
            if cache_key in self.selected_images:
                self.selected_images.remove(cache_key)
                self.update_thumbnail_selection(img_file, False)

    def on_thumbnail_size_change(self, event):
        """缩略图大小更改事件"""
        self.thumbnail_size = self.size_var.get()

        # 清空缩略图缓存
        self.image_thumbnails.clear()

        # 重新生成所有缩略图
        if self.image_files:
            self.status_label.config(text="正在重新生成缩略图...")
            self.progress['value'] = 0
            self.progress['maximum'] = len(self.image_files)
            self.progress.pack(fill=tk.X, pady=(0, 5))

            # 重新加载缩略图
            self.load_thumbnails_batch()

    def stop_loading(self):
        """停止加载"""
        self.loading_active = False

        # 取消所有未完成的任务
        if self.executor:
            for future in self.futures.keys():
                future.cancel()
            self.executor.shutdown(wait=False)

        self.status_label.config(text="加载已停止")
        self.stop_btn.config(state=tk.DISABLED)

        # 如果已有缩略图，启用控制按钮
        if len(self.thumbnail_widgets) > 0:
            self.select_all_btn.config(state=tk.NORMAL)
            self.deselect_all_btn.config(state=tk.NORMAL)
            self.open_selected_btn.config(state=tk.NORMAL)
            self.move_to_pending_btn.config(state=tk.NORMAL)
            self.smart_merge_btn.config(state=tk.NORMAL)

    def reset_ui_state(self):
        """重置UI状态"""
        self.stop_btn.config(state=tk.DISABLED)
        if len(self.image_files) > 0 and len(self.thumbnail_widgets) > 0:
            self.select_all_btn.config(state=tk.NORMAL)
            self.deselect_all_btn.config(state=tk.NORMAL)
            self.open_selected_btn.config(state=tk.NORMAL)
            self.move_to_pending_btn.config(state=tk.NORMAL)
            self.smart_merge_btn.config(state=tk.NORMAL)

    def format_size(self, size):
        """格式化文件大小"""
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size < 1024.0:
                return f"{size:.1f} {unit}"
            size /= 1024.0
        return f"{size:.1f} TB"

    def show_error(self, message):
        """显示错误信息"""
        messagebox.showerror("错误", message)
        self.status_label.config(text="加载失败")
        self.progress['value'] = 0
        self.reset_ui_state()

    def on_closing(self):
        """窗口关闭时的清理工作"""
        self.running = False
        self.loading_active = False

        # 取消滚动任务
        if self.scroll_job:
            self.root.after_cancel(self.scroll_job)

        # 关闭所有图片查看器窗口
        for viewer in self.image_viewer_windows[:]:  # 使用副本遍历
            try:
                viewer.window.destroy()
            except:
                pass
        self.image_viewer_windows.clear()

        if self.executor:
            self.executor.shutdown(wait=False)

        self.root.destroy()


def main():
    """主函数"""
    # 检查依赖
    try:
        import rawpy
        import numpy as np
        import imagehash
    except ImportError as e:
        print("缺少必要的依赖库，请安装：")
        print("pip install rawpy Pillow numpy imagehash")
        print(f"错误: {e}")
        return

    # 创建主窗口
    root = tk.Tk()

    # 设置字体
    try:
        default_font = Font(family="Microsoft YaHei", size=10)
        root.option_add("*Font", default_font)
    except:
        pass

    # 创建应用
    app = StableRawBatchPreviewer(root)

    # 运行主循环
    root.mainloop()


if __name__ == "__main__":
    main()