"""AI 服务封装 — 腾讯混元（图像）+ DeepSeek（智能分组）"""
import logging
from typing import Optional

from flask import current_app
from openai import OpenAI

logger = logging.getLogger(__name__)


DIRECTORY_GROUPING_SYSTEM_PROMPT = """你是一个旅行照片管理助手。分析目录结构并建议分组：

规则：
1. 把日期、地点和目录层级作为分组线索，但不要把某个年份、国家或活动类型预设为无关内容
2. 文件夹名称只是线索；不得仅因名称含“资料”“攻略”“签证”“行程安排”或“原始文件”等字样而排除，其中仍可能有值得记录的照片
3. “日志用”“精选”等整理目录可优先建议，但其他含照片的候选路径必须继续列在 paths 或 excluded 中，确保用户可在预览中恢复
4. 包装目录可以合并到父旅程；只有确认是同一内容的压缩包与解压目录时，才建议把其中一个暂不导入
5. 语义相关的子文件夹只有在目录结构或用户说明提供充分依据时才合并，不根据国家、年份或私人活动名称自行猜测
6. paths 和 excluded 都使用相对于根目录的相对路径，不输出完整绝对路径
7. excluded 只表示“预览时暂不导入”，只用于高置信度缓存、缩略图或重复副本；不确定时默认放入 paths
8. 每个含照片的候选目录必须至少出现在某一组的 paths 或 excluded 中，不能静默遗漏

输出严格 JSON：{"groups":[{"name":"旅程名","paths":["要导入的路径"],"excluded":["暂不导入但可恢复的路径"],"reason":"简短理由"}]}"""


def _get_hunyuan():
    return OpenAI(api_key=current_app.config["LLM_API_KEY"], base_url=current_app.config["LLM_BASE_URL"])


def _get_deepseek():
    return OpenAI(api_key=current_app.config["DEEPSEEK_API_KEY"], base_url=current_app.config["DEEPSEEK_BASE_URL"])


def analyze_images(base64_list, prompt="", exif_info=None, tags=None):
    """腾讯混元图像分析"""
    client = _get_hunyuan()
    model = current_app.config.get("LLM_MODEL", "hunyuan-vision")
    if tags:
        prompt += f" 文案风格：{'、'.join(tags)} "
    if not prompt:
        prompt = "请你结合以下所有图片内容，生成一段朋友圈文案"
    if exif_info:
        if exif_info.get("time"):
            prompt += f"。照片拍摄于 {exif_info['time']}。"
        addr = _reverse_geocode(exif_info.get("latitude"), exif_info.get("longitude"))
        if addr:
            prompt += f" 拍摄地点位于 {addr}。"
    content = [{"type": "text", "text": prompt}]
    for b64 in base64_list:
        content.append({"type": "image_url", "image_url": {"url": b64}})
    try:
        resp = client.chat.completions.create(model=model, messages=[{"role": "user", "content": content}])
        return resp.choices[0].message.content or ""
    except Exception as e:
        logger.error("AI analysis failed: %s", e)
        return f"分析失败: {e}"


def analyze_directory_tree(tree_text: str, user_hint: str = "") -> dict:
    """DeepSeek 分析目录树，返回智能分组建议"""
    client = _get_deepseek()
    model = current_app.config.get("DEEPSEEK_MODEL", "deepseek-chat")

    user_prompt = f"目录结构:\n{tree_text}"
    if user_hint:
        user_prompt += f"\n\n用户说明: {user_hint}"
    user_prompt += "\n\n请分析并输出 JSON。"

    try:
        resp = client.chat.completions.create(
            model=model, messages=[
                {"role": "system", "content": DIRECTORY_GROUPING_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ], temperature=0.1, response_format={"type": "json_object"},
        )
        import json
        result = json.loads(resp.choices[0].message.content)
        logger.info("AI 分组完成: %d 个旅程", len(result.get("groups", [])))
        return result
    except Exception as e:
        logger.error("DeepSeek 分组失败: %s", e)
        return {"groups": [], "error": str(e)}


def _reverse_geocode(lat, lng):
    import requests
    if lat is None or lng is None:
        return None
    amap_key = current_app.config.get("AMAP_API_KEY")
    if amap_key:
        try:
            resp = requests.get("https://restapi.amap.com/v3/geocode/regeo", params={
                "output": "json", "location": f"{lng},{lat}", "key": amap_key}, timeout=5)
            data = resp.json()
            if data.get("status") == "1" and "regeocode" in data:
                return data["regeocode"].get("formatted_address")
        except Exception:
            pass
    opencage_key = current_app.config.get("OPENCAGE_API_KEY")
    if opencage_key:
        try:
            resp = requests.get("https://api.opencagedata.com/geocode/v1/json", params={
                "q": f"{lat}+{lng}", "key": opencage_key}, timeout=5)
            if resp.json().get("results"):
                return resp.json()["results"][0].get("formatted")
        except Exception:
            pass
    return None
