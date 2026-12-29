(() => {
  'use strict';

  async function choose(endpoint, initial = '') {
    const response = await fetch(endpoint, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({initial})
    });
    let data = {};
    try {
      data = await response.json();
    } catch (_) {
      // 后端异常页不是 JSON 时，下面仍会给出稳定的本地提示。
    }
    if (!response.ok) {
      const fallback = globalThis.t ? globalThis.t('common.picker_error') : '无法打开系统文件夹选择窗口';
      const error = new Error(data.error || fallback);
      error.code = data.code || 'picker_error';
      throw error;
    }
    return data.cancelled ? null : data;
  }

  window.LuminaireFolderPicker = Object.freeze({choose});
})();
