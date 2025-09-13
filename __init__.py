"""ComfyUI Auto Watermark Plugin

SPDX-License-Identifier: GPL-3.0-or-later
Copyright (C) 2025 bosima

本文件受 GNU GPL v3 或更高版本许可约束；查看根目录 LICENSE 以获取完整文本。

需求精简：移除 api_token、上传加水印、预览接口。
仅对 SaveImage 输出结果添加水印，可配置字体大小 / 自动缩放。
"""

import os
import json
import time
import asyncio
from typing import Dict, Tuple
from PIL import Image, ImageDraw, ImageFont
import folder_paths  # noqa: F401
from server import PromptServer
from aiohttp import web

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")

DEFAULT_CONFIG = {
    "watermark_text": "© My Watermark 2025",
    "position": "bottom-right",
    "font_size": 24,
    "auto_scale": False,
    "opacity": 128,
    "color": "#FFFFFF",
    "font_name": "",  # 指定 fonts/ 目录下文件名（留空=第一个）
    "enabled": True
}

_CONFIG_CACHE = None
_CONFIG_MTIME = 0.0
_CONFIG_CACHE_TTL = 2.0
_FONT_CACHE: Dict[Tuple[str, int], ImageFont.FreeTypeFont] = {}
_INTERNAL_FONT_PATH = None  # 内置字体路径（缓存当前解析的目标）
_INTERNAL_FONT_LIST = None  # 缓存字体列表
_original_save_images = None

def load_config(force: bool = False):
    global _CONFIG_CACHE, _CONFIG_MTIME
    try:
        file_mtime = os.path.getmtime(CONFIG_PATH) if os.path.exists(CONFIG_PATH) else 0
    except OSError:
        file_mtime = 0
    now = time.time()
    if (not force and _CONFIG_CACHE is not None and
            (now - _CONFIG_MTIME) < _CONFIG_CACHE_TTL and
            (not os.path.exists(CONFIG_PATH) or file_mtime <= _CONFIG_MTIME)):
        return _CONFIG_CACHE
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                cfg = json.load(f)
        except Exception:
            cfg = DEFAULT_CONFIG.copy()
    else:
        save_config(DEFAULT_CONFIG)
        cfg = DEFAULT_CONFIG.copy()
    changed = False
    for k, v in DEFAULT_CONFIG.items():
        if k not in cfg:
            cfg[k] = v
            changed = True
    if changed:
        save_config(cfg)
    _CONFIG_CACHE = cfg
    _CONFIG_MTIME = now
    return cfg

def save_config(cfg: dict):
    tmp = CONFIG_PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, indent=4, ensure_ascii=False)
    os.replace(tmp, CONFIG_PATH)
    global _CONFIG_CACHE, _CONFIG_MTIME
    _CONFIG_CACHE = cfg
    _CONFIG_MTIME = time.time()

def _list_internal_fonts():
    """返回 fonts/ 目录下可用字体文件列表（文件名排序），缓存结果。"""
    global _INTERNAL_FONT_LIST
    if _INTERNAL_FONT_LIST is not None:
        return _INTERNAL_FONT_LIST
    plugin_dir = os.path.dirname(__file__)
    fonts_dir = os.path.join(plugin_dir, 'fonts')
    results = []
    if os.path.isdir(fonts_dir):
        for name in sorted(os.listdir(fonts_dir)):
            lower = name.lower()
            if lower.endswith('.ttf') or lower.endswith('.otf'):
                candidate = os.path.join(fonts_dir, name)
                try:
                    ImageFont.truetype(candidate, 12)
                    results.append(name)
                except Exception:
                    pass
    _INTERNAL_FONT_LIST = results
    return results

def _resolve_internal_font(font_name: str | None):
    """根据 font_name 解析字体路径，找不到则回退第一个，再无则默认字体。"""
    global _INTERNAL_FONT_PATH
    # 若当前缓存与请求字体不匹配则重新解析
    chosen = None
    plugin_dir = os.path.dirname(__file__)
    fonts_dir = os.path.join(plugin_dir, 'fonts')
    available = _list_internal_fonts()
    if font_name and font_name in available:
        chosen = os.path.join(fonts_dir, font_name)
    elif available:
        chosen = os.path.join(fonts_dir, available[0])
    else:
        chosen = ''
    if _INTERNAL_FONT_PATH != chosen:
        if chosen:
            print(f"[Auto Watermark] Using internal font: {os.path.basename(chosen)}")
        else:
            print('[Auto Watermark] Using default PIL font (no internal fonts found).')
        _INTERNAL_FONT_PATH = chosen
    return _INTERNAL_FONT_PATH

def get_font(size: int, font_name: str | None):
    path = _resolve_internal_font(font_name)
    key = (path or '__default__', size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    try:
        if path:
            font = ImageFont.truetype(path, size)
        else:
            font = ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font

def parse_hex_color(color: str):
    if not isinstance(color, str):
        return (255, 255, 255)
    c = color.strip().lstrip('#')
    if len(c) == 3:
        try:
            return tuple(int(x * 2, 16) for x in c)
        except Exception:
            return (255, 255, 255)
    if len(c) == 6:
        try:
            return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
        except Exception:
            return (255, 255, 255)
    return (255, 255, 255)

def add_watermark(image: Image.Image, text: str, position: str, font_size: int, opacity: int, color_hex: str, auto_scale: bool, font_name: str | None):
    if not text or not text.strip():
        return image
    img_w, img_h = image.size
    eff_size = font_size
    if auto_scale and font_size > 0:
        eff_size = max(8, int(font_size * (img_w / 1024.0)))
    font = get_font(eff_size, font_name)
    base = image if image.mode == 'RGBA' else image.convert('RGBA')
    draw = ImageDraw.Draw(base)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x, y = 10, 10
    if position == 'bottom-right':
        x = img_w - tw - 10
        y = img_h - th - 10
    elif position == 'bottom-left':
        x = 10
        y = img_h - th - 10
    elif position == 'top-right':
        x = img_w - tw - 10
        y = 10
    elif position == 'center':
        x = (img_w - tw) // 2
        y = (img_h - th) // 2
    color = parse_hex_color(color_hex)
    txt_layer = Image.new('RGBA', base.size, (255, 255, 255, 0))
    txt_draw = ImageDraw.Draw(txt_layer)
    txt_draw.text((x, y), text, fill=color + (max(0, min(255, int(opacity))),), font=font)
    merged = Image.alpha_composite(base, txt_layer)
    return merged.convert('RGB')

class WatermarkSaveImageHook:
    @classmethod
    def apply_hook(cls):
        global _original_save_images
        from nodes import SaveImage
        if _original_save_images is None:
            _original_save_images = SaveImage.save_images
        def hooked_save_images(self, images, filename_prefix="ComfyUI", prompt=None, extra_pnginfo=None):
            try:
                cfg = load_config()
            except Exception:
                return _original_save_images(self, images, filename_prefix, prompt, extra_pnginfo)
            if not cfg.get('enabled', True):
                return _original_save_images(self, images, filename_prefix, prompt, extra_pnginfo)
            processed = []
            for img in images:
                try:
                    arr = 255. * img.cpu().numpy()
                    pil = Image.fromarray(arr.astype('uint8'), 'RGB')
                    pil = add_watermark(
                        pil,
                        cfg.get('watermark_text', ''),
                        cfg.get('position', 'bottom-right'),
                        int(cfg.get('font_size', 24)),
                        int(cfg.get('opacity', 128)),
                        cfg.get('color', '#FFFFFF'),
                        bool(cfg.get('auto_scale', False)),
                        cfg.get('font_name', '')
                    )
                    import torch, numpy as np
                    np_img = np.array(pil).astype('float32') / 255.0
                    t = torch.from_numpy(np_img)[None,]
                    processed.append(t.squeeze(0))
                except Exception:
                    processed.append(img)
            return _original_save_images(self, processed, filename_prefix, prompt, extra_pnginfo)
        SaveImage.save_images = hooked_save_images

@PromptServer.instance.routes.get("/auto_watermark/config")
async def get_config(request):
    return web.json_response(load_config())

@PromptServer.instance.routes.post("/auto_watermark/config")
async def update_config(request):
    cfg = load_config()
    try:
        incoming = await request.json()
    except Exception:
        return web.json_response({'status': 'invalid_json'}, status=400)
    allowed = set(DEFAULT_CONFIG.keys())
    for k, v in incoming.items():
        if k in allowed:
            cfg[k] = v
    # 修改字体后清空缓存字体，重新选择
    if 'font_name' in incoming:
        global _INTERNAL_FONT_PATH
        _INTERNAL_FONT_PATH = None
        # 不立即清 list（仍可复用）。
    save_config(cfg)
    return web.json_response({'status': 'success'})

@PromptServer.instance.routes.get("/auto_watermark/fonts")
async def list_fonts(request):
    return web.json_response({"fonts": _list_internal_fonts()})

def setup():
    print('[Auto Watermark] Setting up hook...')
    try:
        WatermarkSaveImageHook.apply_hook()
        print('[Auto Watermark] Hook applied.')
    except Exception as e:
        print(f'[Auto Watermark] Hook failed: {e}')

WEB_DIRECTORY = "./web"
NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}

@PromptServer.instance.routes.get("/auto_watermark/setup")
async def setup_trigger(request):
    setup()
    return web.Response(text="Watermark hook applied")

async def delayed_setup():
    await asyncio.sleep(1)
    setup()

PromptServer.instance.loop.create_task(delayed_setup())

print('[Auto Watermark Plugin] Loaded. Waiting for hook...')