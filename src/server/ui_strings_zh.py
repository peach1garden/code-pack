"""Simplified Chinese UI labels and tooltip copy for the web interface."""

from __future__ import annotations

from typing import TypedDict


class UIEntry(TypedDict, total=False):
    """A single UI string entry with optional tooltip and placeholder."""

    label: str
    tooltip: str
    placeholder: str


UI_STRINGS: dict[str, UIEntry] = {
    "btn_ingest": {
        "label": "开始打包",
        "tooltip": "把仓库内容整理成一份文本，方便复制给 AI 阅读。",
    },
    "input_url": {
        "label": "仓库链接",
        "placeholder": "https://github.com/用户名/仓库名",
        "tooltip": "粘贴 GitHub 等公开仓库地址；私有仓库需填写下方令牌。",
    },
    "pattern_include": {
        "label": "只打包这些",
        "placeholder": "src/, *.py",
        "tooltip": "只保留匹配的文件，例如 src/、*.py。留空表示不限制。",
    },
    "pattern_exclude": {
        "label": "排除这些",
        "placeholder": "tests/, *.png",
        "tooltip": "跳过不需要的文件，例如测试、图片、依赖目录。",
    },
    "max_file_size": {
        "label": "单文件大小上限",
        "tooltip": "超过此大小的文件不写入结果，避免超大文件拖慢速度。",
    },
    "pat_private": {
        "label": "私有仓库",
        "tooltip": "勾选后填写访问令牌，用于拉取非公开仓库。",
    },
    "pat_token": {
        "label": "私有仓库令牌",
        "placeholder": "Personal Access Token",
        "tooltip": "仅用于本次拉取，用完后不会保存；公开仓库可不用填。",
    },
    "pat_help": {
        "label": "获取令牌",
    },
    "pat_tooltip_items": {
        "label": "令牌说明",
        "tooltip": "令牌不会保存；仅用于克隆；浏览器不缓存；处理完即删除副本。",
    },
    "examples": {
        "label": "试试这些示例仓库：",
    },
    "output_digest": {
        "label": "默认格式",
        "tooltip": "最常用的 plain 文本，兼容性好，速度最快。",
    },
    "output_xml": {
        "label": "XML 格式",
        "tooltip": "结构更清晰，适合程序解析；文件会稍大一些。",
    },
    "output_markdown": {
        "label": "Markdown 格式",
        "tooltip": "标题层级清楚，适合人工阅读和部分 AI 工具。",
    },
    "output_plain": {
        "label": "纯文本",
        "tooltip": "最干净的无格式文本，体积通常最小。",
    },
    "opt_compress": {
        "label": "智能压缩代码",
        "tooltip": "只保留函数/类骨架，显著减少字数；深度分析时建议关闭。",
    },
    "opt_remove_comments": {
        "label": "去掉注释",
        "tooltip": "删除代码里的说明文字，让 AI 更聚焦逻辑。",
    },
    "opt_remove_empty_lines": {
        "label": "去掉空行",
        "tooltip": "压缩行距，减少无关空白。",
    },
    "opt_line_numbers": {
        "label": "显示行号",
        "tooltip": "方便 AI 引用「第几行」，但会略增字数。",
    },
    "opt_file_summary": {
        "label": "文件统计摘要",
        "tooltip": "开头列出文件数、总字数等概览信息。",
    },
    "opt_dir_structure": {
        "label": "目录树",
        "tooltip": "在正文前附上文件夹结构，帮助 AI 理解项目布局。",
    },
    "opt_parsable": {
        "label": "严格转义",
        "tooltip": "特殊符号会转义，便于程序读取；一般给 AI 看可不开。",
    },
    "advanced_section": {
        "label": "高级选项",
        "tooltip": "需要特殊格式或压缩时再展开；默认不用改。",
    },
    "btn_reset_options": {
        "label": "一键重置",
        "tooltip": "恢复为默认的普通打包选项（默认格式、关闭压缩等）。",
    },
    "advanced_slow_hint": {
        "label": "已开启高级选项，首次处理可能稍慢，请稍候。",
    },
    "output_format_group": {
        "label": "输出格式",
    },
    "loading": {
        "label": "正在拉取仓库…",
    },
    "processing": {
        "label": "正在打包…",
    },
    "btn_repack": {
        "label": "重新打包选中项",
        "tooltip": "只打包你勾选的文件，适合缩小体积、聚焦模块。",
    },
    "tab_summary": {
        "label": "概览",
    },
    "tab_tree": {
        "label": "目录结构",
    },
    "tab_content": {
        "label": "文件内容",
    },
    "tab_files": {
        "label": "文件列表",
        "tooltip": "查看每个文件大小，勾选需要的再打包一次。",
    },
    "security_alert": {
        "label": "安全提示",
        "tooltip": "检测到可能含密钥的文件，已自动跳过，避免泄露。",
    },
    "top_files": {
        "label": "体积最大的文件",
        "tooltip": "按字数占比排序，帮助判断哪些文件最占空间。",
    },
    "btn_copy": {
        "label": "复制",
    },
    "btn_copy_all": {
        "label": "复制全部",
    },
    "btn_download": {
        "label": "下载",
    },
    "copied": {
        "label": "已复制",
    },
    "section_options": {
        "label": "打包选项",
    },
    "section_divider": {
        "label": "或",
    },
    "upload_section": {
        "label": "本地上传",
        "tooltip": "上传 ZIP 或整个文件夹，无需 Git 链接。默认不超过 100 MB、10000 个文件，可通过 ZIP_MAX_UNCOMPRESSED_MB、ZIP_MAX_FILES 调整。",
    },
    "upload_zip": {
        "label": "选择 ZIP",
    },
    "upload_folder": {
        "label": "选择文件夹",
    },
    "btn_upload": {
        "label": "上传并打包",
    },
    "upload_hint": {
        "label": "无需 Git 链接，直接打包本地代码。",
    },
    "upload_clear": {
        "label": "取消选择",
    },
}


def get_ui_strings() -> dict[str, UIEntry]:
    """Return UI string dictionary for Jinja templates."""
    return UI_STRINGS
