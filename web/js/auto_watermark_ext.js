// ComfyUI Auto Watermark Plugin settings integration
// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2025 bosima
// See LICENSE for full license text.
// Auto Watermark ComfyUI settings integration (extension style)
// Loads config, registers settings items, provides a small inline preview widget.
// This follows the pattern used by KJNodes: using app.registerExtension + app.ui.settings.addSetting

import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";

const EXT_NAME = "AutoWatermark.Settings";
const CONFIG_URL = "/auto_watermark/config";
// 预览接口已移除，前端不再展示预览图。

const FIELDS = [
  { id: "watermark_text", name: "Text", type: "text", defaultValue: "© FireflySoft 2025" },
  { id: "position", name: "Position", type: "combo", options: ["bottom-right","bottom-left","top-right","top-left","center"], defaultValue: "bottom-right" },
  { id: "font_size", name: "Font Size (base 1024w)", type: "number", defaultValue: 24, min:4, max:512, step:1 },
  { id: "auto_scale", name: "Auto Scale", type: "boolean", defaultValue: false },
  { id: "opacity", name: "Opacity (0-255)", type: "number", defaultValue: 128, min:0, max:255, step:1 },
  { id: "color", name: "Color", type: "color", defaultValue: "#ffffff" },
  { id: "font_name", name: "Font", type: "combo", options: [], defaultValue: "" },
  { id: "enabled", name: "Enabled", type: "boolean", defaultValue: true }
];

let currentConfig = null;
let saving = false;
let saveTimer = null;

async function loadConfig() {
  try {
    const r = await fetch(CONFIG_URL);
    if (!r.ok) throw new Error("http error" + r.status);
    currentConfig = await r.json();
  } catch (e) {
    console.warn("[AutoWatermark] load config failed", e);
    currentConfig = {};
  }
}

function scheduleSave(fieldId, value) {
  if (!currentConfig) return;
  if (["font_size","opacity"].includes(fieldId)) {
    const n = Number(value);
    if (!Number.isNaN(n)) value = n;
  }
  currentConfig[fieldId] = value;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => saveAll(), 500);
}

async function saveAll() {
  if (!currentConfig) return;
  if (saving) return;
  saving = true;
  try {
  const headers = { "Content-Type": "application/json" };
    const r = await fetch(CONFIG_URL, { method: "POST", headers, body: JSON.stringify(currentConfig) });
    if (!r.ok) console.warn("[AutoWatermark] save failed", r.status);
  } catch (e) {
    console.error("[AutoWatermark] save error", e);
  } finally {
    saving = false;
  }
}

// 预览功能移除，后端已无预览接口。

function registerSettings() {
  if (!app?.ui?.settings) return;
  // Group ID prefix; ComfyUI groups by id segments before first dot.
  const groupPrefix = "AutoWatermark";

  for (const f of FIELDS) {
    // Avoid double registration (page reload within dev env)
    if (app.ui.settings.getSettingElement && app.ui.settings.getSettingElement(`${groupPrefix}.${f.id}`)) continue;

    const base = {
      id: `${groupPrefix}.${f.id}`,
      name: `AutoWM: ${f.name}`,
      defaultValue: f.defaultValue,
      type: f.type,
      tooltip: `Auto Watermark setting: ${f.id}`,
      onChange: (val) => scheduleSave(f.id, val)
    };

    if (f.type === "combo") base.options = f.options;
    if (f.type === "number") {
      if (f.min !== undefined) base.min = f.min;
      if (f.max !== undefined) base.max = f.max;
      if (f.step !== undefined) base.step = f.step;
    }

    // Provide initial value from loaded config (ensure number fields are numeric)
    if (currentConfig && f.id in currentConfig) {
      let v = currentConfig[f.id];
      if (f.type === 'number') {
        const n = Number(v);
        if (!Number.isNaN(n)) v = n; else v = f.defaultValue;
      }
      base.defaultValue = v;
    }

    // Extra defensive: font_size specifically sometimes未渲染 -> enforce sane default
    if (f.id === 'font_size' && (typeof base.defaultValue !== 'number' || Number.isNaN(base.defaultValue))) {
      base.defaultValue = 24;
    }

    try {
      app.ui.settings.addSetting(base);
    } catch (e) {
      console.warn('[AutoWatermark] addSetting failed for', f.id, e);
    }

    // Fallback: if element still missing (某些版本前端可能忽略无效 number 值)手动插入一个行
    setTimeout(() => {
      const el = app.ui.settings.getSettingElement?.(`${groupPrefix}.${f.id}`);
      if (!el) {
        console.warn('[AutoWatermark] setting element missing, injecting fallback for', f.id);
        const container = document.querySelector('#app .comfy-settings, .comfy-settings');
        if (container) {
          const row = document.createElement('div');
          row.className = 'comfy-setting-item';
          const label = document.createElement('label');
            label.textContent = `AutoWM: ${f.name}`;
          label.style.marginRight = '8px';
          row.appendChild(label);
          let input;
          if (f.type === 'number') {
            input = document.createElement('input');
            input.type = 'number';
            if (f.min !== undefined) input.min = f.min;
            if (f.max !== undefined) input.max = f.max;
            if (f.step !== undefined) input.step = f.step;
            input.value = base.defaultValue;
            input.addEventListener('change', () => scheduleSave(f.id, Number(input.value)));
          } else if (f.type === 'boolean') {
            input = document.createElement('input');
            input.type = 'checkbox';
            input.checked = !!base.defaultValue;
            input.addEventListener('change', () => scheduleSave(f.id, input.checked));
          } else if (f.type === 'color') {
            input = document.createElement('input');
            input.type = 'color';
            input.value = base.defaultValue || '#ffffff';
            input.addEventListener('input', () => scheduleSave(f.id, input.value));
          } else if (f.type === 'combo') {
            input = document.createElement('select');
            (f.options || []).forEach(opt => {
              const o = document.createElement('option');
              o.value = opt;
              o.textContent = opt === '' ? '(auto)' : opt;
              if (opt === base.defaultValue) o.selected = true;
              input.appendChild(o);
            });
            input.addEventListener('change', () => scheduleSave(f.id, input.value));
          } else { // text
            input = document.createElement('input');
            input.type = 'text';
            input.value = base.defaultValue ?? '';
            input.addEventListener('input', () => scheduleSave(f.id, input.value));
          }
          if (input) {
            input.style.flex = '1';
            row.appendChild(input);
            container.appendChild(row);
          }
        }
      }
    }, 50);
  }

}

async function loadFonts() {
  try {
    const r = await fetch('/auto_watermark/fonts');
    if (!r.ok) return;
    const js = await r.json();
    const list = js.fonts || [];
    const field = FIELDS.find(f => f.id === 'font_name');
    if (field) {
      field.options = [''].concat(list); // '' 表示自动（第一个）
    }
  } catch (e) { /* ignore */ }
}

app.registerExtension({
  name: EXT_NAME,
  async setup() {
    await Promise.all([loadConfig(), loadFonts()]);
    registerSettings();
    // Listen to global config reload events maybe provided by api (optional)
    api.addEventListener?.("progress", () => {}); // placeholder to ensure module kept alive
  },
  init() {
    // Called after UI ready; ensure preview updates if settings panel reopened.
  // no-op
  }
});
